"""Optional normal-window-manager X11 keyboard qualification; no in-app test hook."""
import argparse
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import subprocess
import sys
import time


FIELDS = {
    "Decision title": "Offline decision",
    "Case name": "Next guest invitation",
    "When": "Guest receives a new invitation",
    "Expected outcome": "Guest can comment without a new paid seat",
}


class Unsupported(RuntimeError):
    pass


class Failed(RuntimeError):
    pass


# Opt-in measurements only. Record fixed operation names and numeric counts;
# never capture key values, text, accessibility labels, local paths or records.
_NATIVE_PROFILE = os.environ.get("PB_NATIVE_PROFILE") == "1"
_NATIVE_FAST_AX = os.environ.get("PB_NATIVE_FAST_AX") == "1"
_PROFILE = {}
_PROFILE_FIELDS = ("calls", "elapsed_ns", "units")


def _profile_start():
    return time.monotonic_ns() if _NATIVE_PROFILE else None


def _profile_finish(name, started, units=0):
    if started is None:
        return
    calls, elapsed, previous_units = _PROFILE.get(name, (0, 0, 0))
    _PROFILE[name] = (calls + 1, elapsed + time.monotonic_ns() - started, previous_units + units)


def _profile_snapshot():
    return dict(_PROFILE) if _NATIVE_PROFILE else None


def _profile_delta(before):
    if before is None:
        return None
    return {name: dict(zip(_PROFILE_FIELDS, (value - prior for value, prior in zip(values, before.get(name, (0, 0, 0))))))
            for name, values in sorted(_PROFILE.items()) if before.get(name) != values}


def x11(*args):
    started = _profile_start()
    try:
        return subprocess.run(("/usr/bin/xdotool", *args), check=True,
                              capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise Unsupported(f"Managed X11 capability unavailable: {args[0]}") from error
    finally:
        if started is not None:
            # Categories are fixed, never derived from arbitrary arguments.
            name = {"key":"x11_key", "type":"x11_type", "getwindowpid":"x11_identity",
                    "getwindowname":"x11_identity", "getactivewindow":"x11_identity"}.get(args[0], "x11_other") if args else "x11_other"
            _profile_finish(name, started)


class ManagedWindow:
    """External driver scoped to one disposable, authenticated Xvfb server."""

    def __init__(self, process):
        self.process = process
        windows = x11("search", "--onlyvisible", "--all", "--pid", str(process.pid),
                      "--name", "^ProductBrain$").splitlines()
        if len(windows) != 1 or not re.fullmatch(r"[1-9][0-9]*", windows[0]):
            raise Unsupported("No uniquely identified visible ProductBrain X11 window.")
        self.id = windows[0]
        self.check(active=False)
        # EWMH activation via the WM is intentional: XSetInputFocus on the
        # toplevel does not establish the GTK WebKit widget's internal seat focus.
        x11("windowactivate", "--sync", self.id)
        self.check()

    def check(self, *, active=True):
        if (self.process.poll() is not None or x11("getwindowpid", self.id) != str(self.process.pid)
                or x11("getwindowname", self.id) != "ProductBrain"):
            raise Failed("ProductBrain window PID or title changed.")
        if active and x11("getactivewindow") != self.id:
            raise Failed("ProductBrain is not the active window; no keystroke sent.")

    def key(self, key):
        self.check()
        x11("key", "--clearmodifiers", "--delay", "16", key)

    def type(self, label, content, *, authorized_values=None):
        if (FIELDS if authorized_values is None else authorized_values).get(label) != content:
            raise Failed("Keyboard qualification may only enter fixed test values.")
        self.check()
        x11("type", "--clearmodifiers", "--delay", "18", "--", content)


def private_capture(output, keyboard, name):
    """Optional native evidence: capture only the qualified disposable app."""
    if output is None:
        return
    keyboard.check()
    destination=output/(name+".png")
    try:
        result=subprocess.run(("/usr/bin/import","-window",keyboard.id,"-silent","png:-"),
                              check=True,capture_output=True,timeout=8).stdout
    except (OSError,subprocess.SubprocessError) as error:
        raise Failed("The optional native capture could not read the selected test window.") from error
    keyboard.check()
    if not (result.startswith(b"\x89PNG\r\n\x1a\n") and len(result)<=8*1024*1024):
        raise Failed("Optional native capture did not return a bounded PNG.")
    # No symlinks, no replacements, no public artifact or embedded profile.
    fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as image:
        image.write(result)


def proof_or_pending(condition):
    """A boolean proof is pending until true; Desktop.wait uses None as pending."""
    return True if condition else None


class Desktop:
    def __init__(self, api, bus_error, *, recheck_replaced_reads=False):
        self.api = api
        self.bus_error = bus_error
        self.recheck_replaced_reads = recheck_replaced_reads

    def replaced_read(self, process, read, reason):
        """Retry read-only AX observation of a replaced object; never an action."""
        if not self.recheck_replaced_reads:
            return read()
        for attempt in range(4):
            if process.poll() is not None:
                raise Failed("Installed app exited during accessibility observation.")
            try:
                return read()
            except self.bus_error as error:
                # Match the observed AT-SPI Properties.Get disappearing object,
                # not arbitrary D-Bus errors, failed assertions or timeouts.
                if not re.search(r'Method "Get".*interface "org\.freedesktop\.DBus\.Properties".*object /org/a11y/atspi/accessible/[0-9]+ does not exist',
                                 str(error)):
                    raise
                if attempt==3:
                    raise Failed(reason + ": accessibility observation remained unavailable.") from None
                time.sleep(.12)

    @staticmethod
    def nodes(root, *, require_complete=False):
        # Do not search unrelated apps or allow an unexpectedly huge tree.
        started = _profile_start()
        seen = 0
        todo = [root]
        try:
            for _ in range(1400):
                if not todo:
                    return
                node = todo.pop()
                if started is not None:
                    seen += 1
                yield node
                raw_count=node.getChildCount()
                if require_complete and not 0<=raw_count<=180:
                    raise Failed("Complete accessibility observation exceeded the child bound.")
                count = min(max(raw_count, 0), 180)
                children = (node.getChildAtIndex(index) for index in range(count - 1, -1, -1))
                if require_complete:
                    children=list(children)
                    if any(child is None for child in children):
                        raise LookupError("Complete accessibility observation lost a child.")
                todo.extend(child for child in children if child is not None)
            if require_complete and todo:
                raise Failed("Complete accessibility observation exceeded the tree bound.")
        finally:
            # Inclusive generator lifetime, not a claim of exclusive AX CPU.
            _profile_finish("ax_walk_inclusive", started, seen)

    @staticmethod
    def label(node):
        return " ".join((node.name or "").split())

    def has(self, node, state):
        return node.getState().contains(state)

    def wait(self, process, predicate, reason, *, unsupported=False, seconds=11):
        until = time.monotonic() + seconds
        started = _profile_start()
        attempts = 0
        try:
            while time.monotonic() < until:
                if process.poll() is not None:
                    raise Failed(f"Installed app exited at {reason}: {process.returncode}")
                tick = _profile_start()
                if started is not None:
                    attempts += 1
                try:
                    found = predicate()
                    if found is not None:
                        return found
                except (Failed, Unsupported):
                    raise
                except (LookupError, RuntimeError, self.bus_error):
                    # WebKit swaps accessibility objects across navigation/renders.
                    pass
                finally:
                    _profile_finish("wait_predicate_inclusive", tick)
                pause = _profile_start()
                try:
                    time.sleep(0.15)
                finally:
                    _profile_finish("wait_sleep", pause)
            raise (Unsupported if unsupported else Failed)(reason)
        finally:
            _profile_finish("wait_inclusive", started, attempts)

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
            if _NATIVE_FAST_AX:
                # The same bounded traversal and match; cheap rejection first.
                # Never reuse a node/state across polls or keyboard mutations.
                if node.getRoleName() not in roles:
                    continue
                caption = self.label(node)
                if not (caption == label or (prefix and caption.startswith(label + " "))):
                    continue
                if self.has(node, self.api.STATE_VISIBLE):
                    return node
            else:
                caption = self.label(node)
                if (node.getRoleName() in roles and self.has(node, self.api.STATE_VISIBLE)
                        and (caption == label or (prefix and caption.startswith(label + " ")))):
                    return node
        return None

    def visible_exact_text(self, root, label):
        """Read literal text within a known surface, including unnamed AT-SPI paragraphs."""
        roles = {"paragraph", "static", "text", "label", "description term",
                 "description value", "term", "definition", "list item"}
        for node in self.nodes(root):
            node.clearCache()
            if node.getRoleName() not in roles or not self.has(node, self.api.STATE_VISIBLE):
                continue
            if self.label(node) == label:
                return node
            try:
                if " ".join(self.value(node).split()) == label:
                    return node
            except Unsupported:
                pass
        return None

    def button(self, window, label, *, prefix=False, enabled=False):
        document = self.document(window)
        if document is None:
            return None
        node = self.find(document, label, {"push button"}, prefix=prefix)
        return node if node is not None and (not enabled or self.has(node, self.api.STATE_SENSITIVE)) else None

    def read_first_mode_button(self, window, label):
        """The two aria-pressed editor-mode labels may map to AT-SPI toggle buttons."""
        if label not in {"Read-first view", "Use standard editor"}:
            raise Failed("Unexpected Read-first mode control.")
        document = self.document(window)
        roles = {"push button", "toggle button"}
        node = self.find(document, label, roles) if document is not None else None
        if node is not None:
            node.clearCache()
            if (node.getRoleName() in roles and self.label(node) == label
                    and all(self.has(node, state) for state in (
                        self.api.STATE_VISIBLE, self.api.STATE_SENSITIVE, self.api.STATE_FOCUSABLE))):
                return node
        return None

    def read_first_case_selector(self, window, *, focused=False):
        """Exact two-case canvas selector, uniquely eligible, with fresh AT-SPI state."""
        document = self.document(window)
        matches = []
        for node in self.nodes(document) if document is not None else ():
            if node.getRoleName() not in {"combo box", "popup button"}:
                continue
            node.clearCache()
            if (node.getRoleName() in {"combo box", "popup button"} and self.label(node) == "Case (2)"
                    and all(self.has(node, state) for state in (
                        self.api.STATE_VISIBLE, self.api.STATE_SENSITIVE, self.api.STATE_FOCUSABLE))):
                matches.append(node)
        if len(matches) != 1:
            return None
        node = matches[0]
        if focused and not self.has(node, self.api.STATE_FOCUSED):
            return None
        return node

    def read_first_case_focus_diagnostic(self, window):
        """Bounded booleans only: no case names, selected values or AX labels."""
        record = {"combo_role": False, "exact_name": False, "eligible": False,
                  "exact_focused": False, "any_combo_focused": False, "unavailable": False}
        try:
            document = self.document(window)
            for node in self.nodes(document) if document is not None else ():
                if node.getRoleName() not in {"combo box", "popup button"}:
                    continue
                node.clearCache()
                record["combo_role"] = True
                focused = self.has(node, self.api.STATE_FOCUSED)
                record["any_combo_focused"] |= focused
                if self.label(node) == "Case (2)":
                    record["exact_name"] = True
                    record["eligible"] |= all(self.has(node, state) for state in (
                        self.api.STATE_VISIBLE, self.api.STATE_SENSITIVE, self.api.STATE_FOCUSABLE))
                    record["exact_focused"] |= focused
        except (LookupError, RuntimeError, self.bus_error):
            record["unavailable"] = True
        return record

    def search_launcher(self, window):
        document = self.document(window)
        if document is None:
            return None
        # WebKit can expose the native button with aria-haspopup as a popup
        # button, mapped by AT-SPI to combo box. Keep the action name exact.
        node = self.find(document, "Search", {"push button", "combo box"})
        if node is not None and all(self.has(node, state) for state in
                (self.api.STATE_SENSITIVE, self.api.STATE_FOCUSABLE)):
            return node
        return None

    def field(self, window, label):
        document = self.document(window)
        return None if document is None else self.find(document, label, {"entry", "text"})

    def focused_same_field(self, window, original, role):
        document = self.document(window)
        if document is None:
            return None
        # Reading the exact previously named object is legitimate only while
        # it remains inside the same document, as the same editable, visible,
        # focused object. Never select another field by role or expected text.
        for node in self.nodes(document):
            if node != original:
                continue
            node.clearCache()
            if (node.getRoleName() == role and role in {"entry", "text"}
                    and all(self.has(node, state) for state in (self.api.STATE_VISIBLE,
                        self.api.STATE_SHOWING, self.api.STATE_FOCUSED, self.api.STATE_EDITABLE))):
                return node
        return None

    @staticmethod
    def value(field):
        try:
            text = field.queryText()
        except NotImplementedError as error:
            raise Unsupported("Accessible field text cannot be read.") from error
        return text.getText(0, text.characterCount)

    def tab_to(self, process, window, keyboard, locate, label, *, attempts=55, required=False):
        self.wait(process, locate, f"Missing keyboard target: {label}", unsupported=not required)
        seen = set()
        for _ in range(attempts):
            def observe():
                target = locate()
                if target is not None:
                    target.clearCache()
                    if self.has(target, self.api.STATE_FOCUSED):
                        return target, None
                # On required paths the extra focus scan is diagnostic only.
                if not (_NATIVE_FAST_AX and required):
                    document = self.document(window)
                    focused = next((node for node in self.nodes(document)
                                    if self.has(node, self.api.STATE_FOCUSED)), None) if document else None
                    if focused is not None:
                        return None, (focused.getRoleName(), self.label(focused))
                return None, None
            target, observation = self.replaced_read(process, observe, "Fresh keyboard target: " + label)
            if target is not None:
                return target
            if observation is not None:
                seen.add(observation)
            keyboard.key("Tab")
            time.sleep(0.12)
        if required or len(seen) >= 2:
            raise Failed(f"Native Tab changed accessible focus but could not reach {label}.")
        raise Unsupported(f"Native Tab did not expose a usable focus path to {label}.")

    def activate(self, process, window, keyboard, label, *, prefix=False):
        self.tab_to(process, window, keyboard,
                    lambda: self.button(window, label, prefix=prefix, enabled=True), label)
        keyboard.key("Return")

    def reveal_citation(self, process, window, keyboard, scope, label, phase):
        # A disclosure can be below the current scrollport after layout
        # changes. Its exact semantic button must be visible and eligible,
        # then real keyboard focus must scroll it into showing state before
        # activation. Never send Return to a merely matching text node.
        def locate():
            area=scope()
            if area is None: return None
            hits=[]
            for node in self.nodes(area):
                if node.getRoleName() not in {"push button","toggle button"}: continue
                node.clearCache()
                if self.label(node)==label and all(self.has(node,state) for state in
                        (self.api.STATE_VISIBLE,self.api.STATE_FOCUSABLE,self.api.STATE_SENSITIVE)):
                    hits.append(node)
            return hits[0] if len(hits)==1 else None
        try:
            target=self.tab_to(process,window,keyboard,locate,phase,required=True)
            def focused_showing():
                current=locate()
                if current is None or current!=target: return None
                current.clearCache()
                return current if all(self.has(current,state) for state in
                    (self.api.STATE_FOCUSED,self.api.STATE_SHOWING)) else None
            self.wait(process,focused_showing,phase+": exact disclosure did not scroll to actual focused showing state.")
            keyboard.check()
            keyboard.key("Return")
            self.wait(process,focused_showing,phase+": exact disclosure lost keyboard focus after activation.")
        except Failed:
            area=scope()
            allowed={"push button","toggle button","summary","section","panel","static","label"}
            exact=[]
            for node in self.nodes(area) if area else ():
                if self.label(node)==label and len(exact)<8:
                    node.clearCache()
                    exact.append((node.getRoleName() if node.getRoleName() in allowed else "other",
                        *(self.has(node,state) for state in (self.api.STATE_VISIBLE,self.api.STATE_SHOWING,
                            self.api.STATE_FOCUSABLE,self.api.STATE_SENSITIVE,self.api.STATE_FOCUSED))))
            print(f"Native exact citation diagnostic {phase} (role,visible,showing,focusable,sensitive,focused): {exact}",flush=True)
            raise

    def fill(self, process, window, keyboard, label, content, *, authorized_values=None, locate=None, required=False):
        locate = locate or (lambda: self.field(window, label))
        field = self.tab_to(process, window, keyboard, locate, label, required=required)
        if self.value(field):
            raise Failed(f"Fresh editor unexpectedly had a value: {label}")
        role = field.getRoleName()
        keyboard.type(label, content, authorized_values=authorized_values)

        def complete():
            # Whether the desktop still gives the editor its label or not,
            # verify exact characters from the original live control.
            current = self.focused_same_field(window, field, role)
            if current is None or self.value(current) != content:
                return None
            named = locate()
            if named != current:
                print(f"ACCESSIBILITY GAP: {label} no longer resolves by name during native edit; "
                      "exact text read only from the original still-focused control.", flush=True)
            return True

        try:
            self.wait(process, complete, f"Managed native keyboard did not establish exact content: {label}", seconds=5)
        except Failed:
            current = self.focused_same_field(window, field, role)
            named = locate()
            count = len(self.value(current)) if current is not None else None
            dirty = self.has_status(window, "Unsaved changes") is True
            print(f"Native input diagnostic for {label}: exact same focused editable={current is not None}; "
                  f"named original={named == field}; AT-SPI length={count}; expected length={len(content)}; "
                  f"dirty={dirty}.", flush=True)
            raise

    OWNER_FIELD_NAMES = frozenset({
        "What must stay true", "Who or what is excluded", "Unresolved questions",
        "Proposed outcome", "Expected paid seats", "Previous citation, only if this is a revision",
        "Search saved cases", "Search by name or ID", "Retained manifest fingerprint",
        "When", "Citation", "New workspace name", "New private workspace name",
    })

    def owner_named_field(self, window, label):
        if label not in self.OWNER_FIELD_NAMES:
            raise Failed("Strict owner-field witness only permits its fixed control names.")
        document = self.document(window)
        matches = []
        if document is not None:
            for node in self.nodes(document):
                if node.getRoleName() not in {"entry", "text"}:
                    continue
                node.clearCache()
                if (self.label(node) == label
                        and all(self.has(node, state) for state in (
                            self.api.STATE_VISIBLE, self.api.STATE_FOCUSABLE,
                            self.api.STATE_SENSITIVE, self.api.STATE_EDITABLE))):
                    matches.append(node)
        return matches[0] if len(matches) == 1 else None

    def owner_field_edit(self, process, window, keyboard, label, content, *, expected="", authorized_values):
        """Exact named live control before/after clear and re-entry; no role fallback."""
        if authorized_values.get(label) != content:
            raise Failed("Strict owner-field witness may only enter authorized fixed values.")
        locate = lambda: self.owner_named_field(window, label)
        field = self.tab_to(process, window, keyboard, locate, label, required=True)
        role = field.getRoleName()

        def exact(value):
            named = locate()
            current = self.focused_same_field(window, field, role)
            if named is not None and named == field and current == field and self.value(current) == value:
                return True
            return None

        def verify(value, stage):
            try:
                self.wait(process, lambda: exact(value),
                          f"Strict native owner field lost its exact name, focus or value: {label} ({stage})",
                          seconds=5)
            except Failed:
                # Fixed labels and booleans only; no private field value or
                # accessibility text. Preserve every strict check.
                try:
                    named = locate()
                    field.clearCache()
                    same = named == field
                    visible = self.has(field,self.api.STATE_VISIBLE)
                    showing = self.has(field,self.api.STATE_SHOWING)
                    focused = self.has(field,self.api.STATE_FOCUSED)
                    editable = self.has(field,self.api.STATE_EDITABLE)
                    value_ok = self.value(field)==value
                    print(f"Native strict owner field diagnostic {label} ({stage}): "
                          f"same_named={same}, visible={visible}, showing={showing}, "
                          f"focused={focused}, editable={editable}, exact_value={value_ok}",flush=True)
                except (LookupError,RuntimeError,Unsupported,self.bus_error):
                    print(f"Native strict owner field diagnostic {label} ({stage}): unavailable",flush=True)
                raise

        verify(expected, "before edit")
        if expected:
            keyboard.key("ctrl+a")
            verify(expected, "selected for clear")
            keyboard.key("BackSpace")
            verify("", "cleared")
        keyboard.type(label, content, authorized_values=authorized_values)
        verify(content, "typed")
        keyboard.key("ctrl+a")
        verify(content, "selected for repeat")
        keyboard.key("BackSpace")
        verify("", "cleared for repeat")
        keyboard.type(label, content, authorized_values=authorized_values)
        verify(content, "re-entered")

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
    def serializer_refusal(self,window,expected):
        """One complete current document must prove exact refusal and no output."""
        document=self.document(window)
        if document is None:return None
        disabled=[];status=False
        for node in self.nodes(document,require_complete=True):
            role=node.getRoleName()
            if role not in {"push button","status bar","paragraph","static","text","label"}:continue
            node.clearCache()
            if not self.has(node,self.api.STATE_VISIBLE):continue
            name=self.label(node)
            if role=="push button":
                if name=="Save reviewed contract…":
                    raise Failed("Failed CSV exposed an output.")
                if name=="Prepare checked contract":
                    disabled.append(not self.has(node,self.api.STATE_SENSITIVE))
                continue
            if name==expected:status=True
            else:
                try:status=status or self.value(node).strip()==expected
                except Unsupported:pass
        return True if disabled==[True] and status else None

    def recovery_description(self, window, label, expected):
        """The exact focused reselect control must carry its reason in the AX tree."""
        target=self.button(window,label,enabled=True)
        if target is None:
            return None
        target.clearCache()
        if not all(self.has(target,state) for state in (
                self.api.STATE_FOCUSED,self.api.STATE_VISIBLE,self.api.STATE_SHOWING)):
            return None
        # aria-describedby may be flattened as the AT-SPI description or
        # represented through the explicitly named group containing the
        # very same button. Never infer a reject from an unrelated notice.
        if (target.description or "").strip()==expected:
            return True
        document=self.document(window)
        if document is None:
            return None
        for group in self.nodes(document):
            if (group.getRoleName() in {"grouping","panel","section"}
                    and self.label(group)==expected and self.has(group,self.api.STATE_VISIBLE)
                    and self.has(group,self.api.STATE_SHOWING)
                    and any(node==target for node in self.nodes(group))):
                return True
        return None

    def finding_region(self, window):
        """Exactly one visible local-investigation surface in the ordinary view."""
        document=self.document(window)
        if document is None:return None
        areas=[]
        for node in self.nodes(document):
            if node.getRoleName() not in {"landmark","region","section","panel","grouping"}:continue
            node.clearCache()
            if self.label(node)=="Saved local investigation" and self.has(node,self.api.STATE_VISIBLE):
                areas.append(node)
        return areas[0] if len(areas)==1 else None

    def finding_status(self, window, expected):
        """Exact visible local finding copy, including WebKit's status bar role.

        Native status text can be a semantic live-region node or its text
        descendant; ordinary static text is accepted only inside this exact
        named surface. Never accept another status elsewhere in the document.
        """
        area=self.finding_region(window)
        if area is None:return None
        roles={"status bar","notification","status","paragraph","static","text","label"}
        for node in self.nodes(area):
            if node.getRoleName() not in roles:continue
            node.clearCache()
            if not self.has(node,self.api.STATE_VISIBLE):continue
            if self.label(node)==expected:return node
            try:
                if self.value(node).strip()==expected:return node
            except Unsupported:pass
        return None

    def finding_control(self,window,label):
        area=self.finding_region(window)
        if area is None:return None
        node=self.find(area,label,{"push button"})
        return node if node is not None and self.has(node,self.api.STATE_SENSITIVE) else None

    def scoped_alert(self, window, scope, expected):
        """Require one visible named surface and its exact semantic alert.

        WebKit AT-SPI maps ApplicationAlert to notification (alert is the
        ApplicationAlertDialog role); other bindings expose alert. Its exact
        visible text may live in an unnamed container's text child. Do not
        match an unrelated alert or hidden/stale cache entry.
        See WebKit AccessibilityAtspi.cpp, roleNamesMap.
        """
        document=self.document(window)
        if document is None:
            return None
        regions=[]
        for node in self.nodes(document):
            node.clearCache()
            if (node.getRoleName() in {"landmark","region","section","panel","grouping"}
                    and self.label(node)==scope and self.has(node,self.api.STATE_VISIBLE)):
                regions.append(node)
        if len(regions)!=1:
            return None
        for alert in self.nodes(regions[0]):
            alert.clearCache()
            if alert.getRoleName() not in {"alert","notification"} or not self.has(alert,self.api.STATE_VISIBLE):
                continue
            for node in self.nodes(alert):
                node.clearCache()
                if not self.has(node,self.api.STATE_VISIBLE):
                    continue
                if self.label(node)==expected:
                    return True
                try:
                    if self.value(node).strip()==expected:
                        return True
                except Unsupported:
                    pass
        return None

    def has_alert(self, window, expected):
        """Diagnostic only: ARIA alert may be AT-SPI notification, not status bar."""
        document=self.document(window)
        if document is None:
            return None
        for alert in self.nodes(document):
            if alert.getRoleName() not in {"alert","notification"} or not self.has(alert,self.api.STATE_VISIBLE):
                continue
            for node in (alert,*self.nodes(alert)):
                if not self.has(node,self.api.STATE_VISIBLE):
                    continue
                if self.label(node)==expected:
                    return True
                try:
                    if self.value(node).strip()==expected:
                        return True
                except Unsupported:
                    continue
        return None




@contextmanager
def launched(binary, cwd, *, env=None):
    process = subprocess.Popen([binary], cwd=cwd, stdin=subprocess.DEVNULL, env=env)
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


def enter(ui, process, *, sample_paths=None):
    window = ui.wait(process, lambda: ui.window(process),
                     "Installed window is not exposed to AT-SPI", unsupported=True)
    ui.wait(process, lambda: ui.document(window),
            "GTK window is exposed, but the installed WebKit document is not", unsupported=True)
    ui.wait(process, lambda: ui.button(window, "Open my product", prefix=True),
            "WebKit has no accessible Open my product button", unsupported=True)
    keyboard = ManagedWindow(process)
    if sample_paths is None:
        ui.activate(process, window, keyboard, "Open my product", prefix=True)
    else:
        def activate_required(label):
            ui.tab_to(process, window, keyboard,
                      lambda: ui.button(window, label, enabled=True), label, required=True)
            keyboard.key("Return")

        activate_required("Explore a fictional example")

        def focused_sample():
            document = ui.document(window)
            heading = ui.find(document, "Would free comments change billing?", {"heading"}) if document else None
            if heading is not None:
                heading.clearCache()
                if ui.has(heading, ui.api.STATE_FOCUSED):
                    return heading
            return None

        ui.wait(process, focused_sample, "Fictional example did not expose its focused heading")
        if any(path.exists() or path.is_symlink() for path in sample_paths):
            raise Failed("Fictional example created a local workspace or owner session before exit.")
        activate_required("Leave example and open my product")
    ui.activate(process, window, keyboard, "Open decision draft")
    ui.wait(process, lambda: ui.button(window, "Save draft"),
            "Normal workspace launch did not expose the draft editor")
    return window, keyboard


def autostart_sentinel(cwd):
    """A private inert unrelated registration, never the real host startup directory."""
    import stat
    config=Path(os.environ["XDG_CONFIG_HOME"])
    if config.is_symlink() or config.resolve(strict=True)!=cwd.resolve(strict=True)/"config" or config.stat().st_uid!=os.geteuid():
        raise Failed("Startup qualification requires the disposable owned config directory.")
    startup=config/"autostart"
    if startup.exists() or startup.is_symlink():
        raise Failed("Startup qualification requires a fresh disposable registry.")
    startup.mkdir(mode=0o700)
    sentinel=startup/"unrelated-disposable.desktop"
    payload=b"[Desktop Entry]\nType=Application\nName=Unrelated disposable sentinel\nExec=/bin/false\nHidden=true\n"
    sentinel.write_bytes(payload)
    sentinel.chmod(0o600)
    saved=sentinel.lstat()
    directory=startup.lstat()
    def verify():
        current=startup.lstat()
        if (not stat.S_ISDIR(current.st_mode) or current.st_uid!=os.geteuid() or
                (current.st_dev,current.st_ino,stat.S_IMODE(current.st_mode))!=(directory.st_dev,directory.st_ino,0o700) or
                set(startup.iterdir())!={sentinel}):
            raise Failed("Startup registry changed, or a new registration appeared.")
        info=sentinel.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or
                (info.st_dev,info.st_ino,stat.S_IMODE(info.st_mode))!=(saved.st_dev,saved.st_ino,0o600) or
                sentinel.read_bytes()!=payload):
            raise Failed("Unrelated inert startup registration changed.")
    verify()
    return verify


def background_off_status(ui,window):
    exact="Off · This build does not start background work."
    roles={"status bar","notification","paragraph","static","text","label"}
    document=ui.document(window)
    if document is None:return None
    heading=ui.find(document,"Background work",{"heading"})
    if heading is None or not ui.has(heading,ui.api.STATE_VISIBLE):return None
    for node in ui.nodes(document):
        if node.getRoleName() not in roles or not ui.has(node,ui.api.STATE_VISIBLE):continue
        if ui.label(node)==exact:return node
        try:
            if ui.value(node).strip()==exact:return node
        except Unsupported:pass
    return None


def inspect_default_background(ui,process,window,keyboard):
    ui.activate(process,window,keyboard,"Settings")
    ui.wait(process,lambda:background_off_status(ui,window),"Ordinary Settings did not show background work Off and unsupported.")
    if any(ui.button(window,label,enabled=True) is not None for label in ("Turn off background work","Turn on background work","Enable autostart")):
        raise Failed("Ordinary unsupported background settings unexpectedly exposed an action.")
    ui.activate(process,window,keyboard,"Close settings")
    ui.wait(process,lambda:ui.button(window,"Save draft"),"Closing Settings did not return to the ordinary draft.")


def qualify(api, bus_error, binary, cwd):
    ui = Desktop(api, bus_error)
    profile = Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    runtime = Path(os.environ["XDG_RUNTIME_DIR"]).resolve(strict=True)
    if profile != cwd.resolve() / "data" or runtime != cwd.resolve() / "run":
        raise Failed("First-launch qualification requires an isolated disposable profile.")
    workspace = profile / "org.productbrain.desktop" / "workspace-v1"
    sample_paths = (workspace, runtime / "productbrain")
    marker = profile / ".productbrain-draft-smoke"
    if any(path.exists() or path.is_symlink() for path in (*sample_paths, marker)):
        raise Failed("First-launch qualification requires a fresh unmarked workspace.")
    verify_startup=autostart_sentinel(cwd)
    with launched(binary, cwd) as first:
        window, keyboard = enter(ui, first, sample_paths=sample_paths)
        inspect_default_background(ui,first,window,keyboard)
        verify_startup()
        print("Installed ProductBrain GTK window and normal WebKit controls exposed.", flush=True)
        if not workspace.is_dir() or workspace.is_symlink():
            raise Failed("Leaving the sample did not create the ordinary local workspace.")
        for label in FIELDS:
            field = ui.wait(first, lambda: ui.field(window, label),
                            f"Fresh editor field missing after leaving sample: {label}")
            if ui.value(field).strip():
                raise Failed(f"Sample content leaked into the fresh editor: {label}")
        if ui.button(window, "Review saved case", enabled=True) is not None:
            raise Failed("Fresh workspace already exposed a committed case after leaving the sample.")
        print("PRODUCTBRAIN_ORDINARY_SAMPLE_ISOLATION_PASS", flush=True)
        for label, value in FIELDS.items():
            ui.fill(first, window, keyboard, label, value)
        ui.wait(first, lambda: ui.has_status(window, "Unsaved changes"),
                "Native keyboard changed field text but did not expose the app's Unsaved changes status")
        ui.activate(first, window, keyboard, "Save draft")
        ui.wait(first, lambda: ui.button(window, "Review saved case", enabled=True),
                "Saved draft did not expose review of a committed revision")
        ui.activate(first, window, keyboard, "Quit")
        if first.wait(timeout=9) != 0:
            raise Failed("Normal Quit returned an error.")
    verify_startup()
    with launched(binary, cwd) as second:
        window, keyboard = enter(ui, second)
        inspect_default_background(ui,second,window,keyboard)
        verify_startup()
        for label, value in FIELDS.items():
            field = ui.wait(second, lambda: ui.field(window, label), f"Reopened editor field missing: {label}")
            if ui.value(field) != value:
                raise Failed(f"Reopened saved field differs: {label}")
        ui.activate(second, window, keyboard, "Review saved case")

        def focused_review_heading():
            doc = ui.document(window)
            heading = ui.find(doc, "Review saved case", {"heading"}) if doc is not None else None
            if heading is None:
                return None
            heading.clearCache()
            return heading if ui.has(heading, api.STATE_FOCUSED) else None

        ui.wait(second, focused_review_heading, "Review did not open with visible heading focus")
        keyboard.key("Escape")

        def restored_review_button():
            button = ui.button(window, "Review saved case", enabled=True)
            if button is not None:
                button.clearCache()
                if ui.has(button, api.STATE_FOCUSED):
                    return button
            return None

        ui.wait(second, restored_review_button, "Escape did not restore keyboard focus to the review button")
        ui.tab_to(second, window, keyboard, lambda: ui.search_launcher(window), "Search", required=True)
        keyboard.key("Return")

        def search_dialog_with_focus():
            document = ui.document(window)
            dialog = ui.find(document, "Find in ProductBrain", {"dialog"}) if document is not None else None
            if dialog is None or ui.find(dialog, "Close search", {"push button"}) is None:
                return None
            for node in ui.nodes(dialog):
                if node.getRoleName() not in {"combo box", "entry", "text"}:
                    continue
                node.clearCache()
                if ui.has(node, api.STATE_FOCUSED) and ui.has(node, api.STATE_VISIBLE):
                    return dialog
            return None

        ui.wait(second, search_dialog_with_focus,
                "Normal Search did not expose its named modal and focused search control")
        keyboard.key("Escape")

        def restored_search():
            document = ui.document(window)
            if document is None or ui.find(document, "Find in ProductBrain", {"dialog"}) is not None:
                return None
            candidate = ui.search_launcher(window)
            if candidate is not None:
                candidate.clearCache()
                if ui.has(candidate, api.STATE_FOCUSED):
                    return candidate
            return None

        ui.wait(second, restored_search, "Escape did not dismiss Search and restore its launcher focus")
        print("Installed Search: named modal exposed, query focused, Escape restored its launcher.", flush=True)
        ui.activate(second, window, keyboard, "Quit")
        if second.wait(timeout=9) != 0:
            raise Failed("Normal Quit after reopen returned an error.")
    verify_startup()
    print("PRODUCTBRAIN_ORDINARY_AUTOSTART_ABSENT_PASS",flush=True)
    print("PASS: native X11 keyboard-only launch, edit, save, quit and reopen preserved the draft; saved review opened and restored focus. Physical keyboard unverified.")



def prepare_early_shard_parent(api,bus_error,binary,cwd):
    """Real independent ordinary parent setup, not a duplicate witness.

    No copied data/authority or acceptance markers. The original qualify()
    remains unchanged on the baseline lane. Every early independent phase
    still fences its own actual saved unmarked incumbent before/after.
    """
    profile=Path(os.environ['XDG_DATA_HOME']).resolve(strict=True)
    runtime=Path(os.environ['XDG_RUNTIME_DIR']).resolve(strict=True)
    if profile!=cwd.resolve()/'data' or runtime!=cwd.resolve()/'run' or os.environ.get('GITHUB_ACTIONS')!='true' or os.geteuid()==0:
        raise Failed('Early shard requires a fresh private hosted profile.')
    workspace=profile/'org.productbrain.desktop'/'workspace-v1'
    if any(path.exists() or path.is_symlink() for path in (workspace,runtime/'productbrain',profile/'.productbrain-draft-smoke')):
        raise Failed('Early shard parent must be fresh.')
    verify_startup=autostart_sentinel(cwd)
    ui=Desktop(api,bus_error)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        for label,value in FIELDS.items():ui.fill(process,window,keyboard,label,value)
        ui.activate(process,window,keyboard,'Save draft')
        ui.wait(process,lambda:ui.button(window,'Review saved case',enabled=True),'Early shard real saved parent unavailable.')
        ui.activate(process,window,keyboard,'Quit')
        if process.wait(timeout=9)!=0:raise Failed('Early shard parent Quit did not complete.')
    verify_startup()
    # Independent fence subsequently requires complete private parent bytes,
    # no active owner/runtime endpoint, and exact orphan/window cleanup.
    from smoke_linux_phase_guard import incumbent_snapshot
    incumbent_snapshot(cwd)

BASELINE_FROM = "2020-01-02T03:04:05Z"


def native_baseline_timing_record(phase, elapsed):
    # Labels are fixed at the 14 checkpoint call sites; emit only measurement
    # data. Timings are never acceptance markers or proof of success.
    if os.environ.get("PB_NATIVE_PROFILE") != "1":
        return
    import json
    print("Native CI timing: " + json.dumps({
        "kind": "baseline-subphase", "phase": phase, "elapsed_ms": round(elapsed * 1000)
    }, sort_keys=True, separators=(",", ":")), flush=True)


def prepare_owner_test_imports():
    """Load exact checked-out owner helpers before any independent witness."""
    root = Path(__file__).resolve().parents[1]
    paths = [str(root / "tests"), str(root)]
    # The baseline used to initialize these paths. Independent checks now
    # run earlier, so give every owner witness the same explicit setup.
    sys.path[:] = paths + [path for path in sys.path if path not in paths]


def qualify_baseline(api, bus_error, binary, cwd, engine, codex_executable=None, build_results=False,capture_dir=None):
    """Use only normal UI for approval, real packaged owner for setup/recovery."""
    from base64 import b64encode
    from datetime import datetime, timezone
    from hashlib import sha256
    from contextlib import closing
    import sqlite3
    baseline_phase_start = time.monotonic()
    def finish_baseline_phase(name):
        nonlocal baseline_phase_start
        now = time.monotonic()
        elapsed = now-baseline_phase_start
        print(f"Native baseline subphase elapsed: {name} {elapsed:.3f}s", flush=True)
        native_baseline_timing_record(name, elapsed)
        baseline_phase_start = now
    # Reuse the ordinary owner protocol fixture's bounded, private, packaged
    # transport. No process or filesystem is accessed outside this CI profile.
    prepare_owner_test_imports()
    from test_approval_owner_ipc import owner
    profile = Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    runtime = Path(os.environ["XDG_RUNTIME_DIR"]).resolve(strict=True) / "productbrain"
    workspace = profile / "org.productbrain.desktop" / "workspace-v1"
    if (profile!=cwd.resolve()/"data" or runtime!=cwd.resolve()/"run"/"productbrain"
            or not workspace.is_dir()):
        raise Failed("Baseline qualification requires the saved draft in this disposable profile.")
    if workspace.is_symlink() or runtime.is_symlink() or (profile / ".productbrain-draft-smoke").exists():
        raise Failed("Baseline qualification must be unmarked and use owned directories.")
    if engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or not engine.is_file():
        raise Failed("Exact packaged engine is required for seed and restart verification.")
    approval_db = workspace / "local-approvals-v1.sqlite3"
    if approval_db.exists():
        raise Failed("Disposable profile already has approval history.")
    selected_folder=cwd/"reviewed-discovery"
    selected_folder.mkdir(mode=0o700)
    retained_raw=b"Reviewed discovery observation.\r\nNot an approved claim.\r\n"
    (selected_folder/"Discovery exercise.txt").write_bytes(retained_raw)
    with owner(workspace,runtime) as send:
        saved=send("read_draft",None)["record"]
        row=next(case for case in saved["body"]["cases"] if case["id"]==saved["body"]["active_case"])
        if saved["revision"]!=1 or row["name"]!=FIELDS["Case name"] or row["outcome"]!=FIELDS["Expected outcome"]:
            raise Failed("Expected the real saved keyboard-authored case before adding evidence.")
        preview=send("discover_preview",{"path":str(selected_folder)})
        selection={"selection":preview["selection"]}
        staged=send("discover_step",selection)["files"][0]["staged"]
        intent={**selection,"staged":staged,"choice":"keep_as_evidence"}
        if send("retain_staged_source",intent)!={"state":"unavailable"}:
            raise Failed("Unreviewed discovery could be kept as evidence.")
        opened=send("inspect_staged_source",{**selection,"staged":staged,"start_line":None,"end_line":None})
        retained=send("retain_staged_source",intent)
        if (not opened.get("can_retain") or retained.get("state")!="retained_evidence"
                or send("retain_staged_source",intent)!=retained or approval_db.exists()
                or send("discover_discard",selection)!={"state":"discarded"}
                or send("read_draft",None)["record"]!=saved):
            raise Failed("Explicit source retention did not preserve the separate draft and approval boundary.")
        raw=b"Next invitations can comment without a new paid seat.\r\nPaid editors keep existing access.\r\n"
        addition=send("add_evidence",{"caption":"Owner review.txt","bytes":b64encode(raw).decode("ascii"),"replaces":None})
        reference=addition.get("reference","")
        if addition.get("state")!="added" or not re.fullmatch(r"[0-9a-f]{32}#text",reference):
            raise Failed("Could not seed the exact source through the packaged owner.")
    scope={"product":saved["product"],"case_id":row["id"]}
    ui=Desktop(api,bus_error)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        def doc():
            return ui.document(window)
        combo_roles={"combo box","popup button"}
        def combos(label):
            root=doc()
            return [node for node in ui.nodes(root) if node.getRoleName() in combo_roles
                    and ui.label(node)==label and all(ui.has(node,state) for state in
                        (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if root else []
        def select_item(label,steps):
            def locate():
                candidates=combos(label)
                return candidates[0] if len(candidates)==1 else None
            try:
                ui.tab_to(process,window,keyboard,locate,label,required=True)
            except (Failed,Unsupported):
                root=doc()
                if root is not None:
                    named={}
                    combo_names={"empty":0,"exact":0,"other":0}
                    for node in ui.nodes(root):
                        role,caption=node.getRoleName(),ui.label(node)
                        if caption==label:
                            named[role]=named.get(role,0)+1
                        if role in combo_roles:
                            combo_names["empty" if not caption else "exact" if caption==label else "other"]+=1
                    print(f"Known baseline field {label!r}: exact-name roles={named}; combo-name counts={combo_names}",flush=True)
                raise
            # Leave WebKit's native popup closed; activating it with Space
            # can divert Tab into another focus context. All these fields
            # start on an empty placeholder, and the cold owner below must
            # recover the exact recorded/none/unknown/open values.
            for _ in range(steps):
                keyboard.key("Down")
            keyboard.key("Tab")
        def text_node(text,roles):
            root=doc()
            return ui.find(root,text,roles) if root else None
        def success():
            return text_node("Baseline approved",{"heading"})
        def open_review():
            ui.activate(process,window,keyboard,"Review saved case")
            # This fresh disposable draft has exactly one saved case. Use the
            # closed native select's next choice; opening the platform popup
            # with Space can leave Tab inside it on some WebKit timings.
            def case_control():
                matches=combos("Saved case")
                return matches[0] if len(matches)==1 else None
            ui.tab_to(process,window,keyboard,case_control,"Saved case",required=True)
            keyboard.key("Down")
            keyboard.key("Tab")
            ui.fill(process,window,keyboard,"Exact citation",reference,
                    authorized_values={"Exact citation":reference})
            ui.activate(process,window,keyboard,"Read case and citation")
            ui.wait(process,lambda:text_node("What the source says",{"heading"}),"Exact source did not open")
        def investigation_text(expected):
            root=doc()
            roles={"paragraph","static","text","label","description value","definition"}
            if root is not None:
                for node in ui.nodes(root):
                    if node.getRoleName() not in roles or not ui.has(node,api.STATE_VISIBLE):
                        continue
                    if ui.label(node)==expected:
                        return node
                    try:
                        if ui.value(node).strip()==expected:
                            return node
                    except Unsupported:
                        pass
            return None

        def select_investigation_packet():
            ui.activate(process,window,keyboard,"Prepare investigation")
            ui.wait(process,lambda:text_node(row["name"],{"heading"}),"Saved-case investigation did not open.")
            def packet_heading_focused():
                node=text_node(row["name"],{"heading"})
                if node is not None:
                    node.clearCache()
                    return node if ui.has(node,api.STATE_FOCUSED) else None
                return None
            ui.wait(process,packet_heading_focused,
                    "Ordinary investigation preparation did not focus its local packet heading.")
            for expected in (
                "Saved case only. No linked evidence.",
                "Local preview. No agent is connected for this handoff.",
                "No model call. No agent launched or billed.",
            ):
                ui.wait(process,lambda:investigation_text(expected),"Missing an exact local investigation boundary: "+expected)
            ui.activate(process,window,keyboard,"Select Markdown")
            ui.wait(process,lambda:investigation_text("If you copy this to an agent, its provider may receive the text."),
                    "Missing manual transfer disclosure.")
            def focused_packet():
                field=ui.field(window,"Investigation Markdown")
                if field is not None:
                    field.clearCache()
                    if ui.has(field,api.STATE_FOCUSED):
                        return field
                return None
            packet=ui.value(ui.wait(process,focused_packet,"Select Markdown did not focus the exact packet."))
            if (row["id"] not in packet or "Case: "+row["name"] not in packet or
                    "most consequential gap" not in packet or raw.decode("ascii").splitlines()[0] in packet):
                raise Failed("Investigation packet did not preserve exact draft-only scope.")
            keyboard.key("Escape")
            def return_to_prepare():
                control=ui.button(window,"Prepare investigation",enabled=True)
                if control is not None:
                    control.clearCache()
                    if ui.has(control,api.STATE_FOCUSED):
                        return control
                return None
            ui.wait(process,return_to_prepare,"Escape did not restore the investigation opener.")
            return packet

        first_investigation=select_investigation_packet()
        if select_investigation_packet()!=first_investigation:
            raise Failed("Reopening changed the same saved-case investigation packet.")
        print("PRODUCTBRAIN_ORDINARY_LOCAL_INVESTIGATION_PREVIEW_PASS",flush=True)

        evidence_action="Inspect evidence"
        ui.activate(process,window,keyboard,evidence_action)
        ui.activate(process,window,keyboard,"Discovery exercise.txt")
        ui.activate(process,window,keyboard,"Compare with a saved case")
        ui.wait(process,lambda:text_node("Review saved case",{"heading"}),
                "Explicit evidence transfer did not open saved-case review.")
        if text_node("What the source says",{"heading"}) is not None:
            raise Failed("Transferring evidence automatically read the case without confirmation.")
        ui.activate(process,window,keyboard,"Read case and citation")
        ui.wait(process,lambda:text_node("What the source says",{"heading"}),
                "The only saved case did not read after deliberate activation.")
        ui.activate(process,window,keyboard,"Return to draft")
        def evidence_opener():
            node=ui.button(window,evidence_action,enabled=True)
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,evidence_opener,"Saved-case review did not restore the original evidence opener.")
        print("PRODUCTBRAIN_ORDINARY_SINGLE_CASE_EVIDENCE_TRANSFER_PASS",flush=True)

        ui.activate(process,window,keyboard,"Product")
        ui.wait(process,lambda:investigation_text(
            "No approved decision is established for the selected saved case. Your draft remains a working copy."),
            "Initial Product Overview did not settle to the unapproved state.")
        ui.activate(process,window,keyboard,"Home")
        ui.activate(process,window,keyboard,"Open decision draft")
        condition=ui.tab_to(process,window,keyboard,lambda:ui.field(window,"When"),"When",required=True)
        if ui.value(condition)!=row["condition"]:
            raise Failed("Expected the original saved condition before opening nested Product Overview.")
        keyboard.key("ctrl+a")
        keyboard.key("BackSpace")
        temporary_condition="This edit stays in the working copy."
        ui.fill(process,window,keyboard,"When",temporary_condition,authorized_values={"When":temporary_condition})
        ui.activate(process,window,keyboard,"Product overview")
        def focused_nested_overview():
            node=text_node("Product overview",{"heading"})
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,focused_nested_overview,"Nested Product Overview did not receive heading focus.")
        keyboard.key("Escape")
        def focused_overview_opener():
            node=ui.button(window,"Product overview",enabled=True)
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,focused_overview_opener,"Escape did not restore the draft Product Overview opener.")
        condition=ui.tab_to(process,window,keyboard,lambda:ui.field(window,"When"),"When",required=True)
        if ui.value(condition)!=temporary_condition or not ui.has_status(window,"Unsaved changes"):
            raise Failed("Returning from Product Overview lost or committed the unsaved working copy.")
        from engine.python.draft_api import action as draft_read
        current=draft_read(workspace,"read_draft",{
            **scope,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]})
        if current.get("state")!="saved_case" or current["record"]["case"]!=row or current["record"]["receipt"]!=saved["receipt"]:
            raise Failed("The unsaved edit changed the exact persisted case or receipt.")
        keyboard.key("ctrl+a")
        keyboard.key("BackSpace")
        ui.fill(process,window,keyboard,"When",row["condition"],authorized_values={"When":row["condition"]})
        print("PRODUCTBRAIN_ORDINARY_DRAFT_OVERVIEW_RETURN_PASS",flush=True)
        def activate_editor_mode(label):
            # WebKit may expose aria-pressed buttons as AT-SPI toggle
            # buttons. Require exact name, eligibility and real Tab focus
            # in either representation rather than treating a missing role
            # match as an optional keyboard probe.
            def eligible():
                root=doc()
                node=ui.find(root,label,{"push button","toggle button"}) if root else None
                if node is not None:
                    node.clearCache()
                    if all(ui.has(node,state) for state in
                           (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE)):
                        return node
                return None
            ui.tab_to(process,window,keyboard,eligible,label,required=True)
            keyboard.key("Return")
        activate_editor_mode("Read-first view")
        ui.activate(process,window,keyboard,"Open full editor")
        ui.wait(process,lambda:ui.button(window,"Read draft",enabled=True),
                "Read First did not enter the full editor.")
        def replace_canvas_field(label,value):
            try:
                ui.tab_to(process,window,keyboard,lambda:ui.field(window,label),label,required=True)
            except (Failed,Unsupported):
                root=doc()
                if root is not None:
                    exact_roles={}
                    text_roles={}
                    for node in ui.nodes(root):
                        role=node.getRoleName()
                        if ui.label(node)==label:
                            exact_roles[role]=exact_roles.get(role,0)+1
                        if role in {"entry","text","paragraph"}:
                            name="exact" if ui.label(node)==label else "empty" if not ui.label(node) else "other"
                            token=role+":"+name
                            text_roles[token]=text_roles.get(token,0)+1
                    print(f"Known read-first field {label!r}: exact-name roles={exact_roles}; text role counts={text_roles}",flush=True)
                raise
            keyboard.key("ctrl+a")
            keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,label,value,authorized_values={label:value})
        replace_canvas_field("When",temporary_condition)
        ui.activate(process,window,keyboard,"Read draft")
        ui.activate(process,window,keyboard,"Edit expected outcome")
        replace_canvas_field("Expected outcome","Discard this outcome edit.")
        keyboard.key("Escape")
        def continued_canvas_focus():
            node=ui.button(window,"Edit expected outcome",enabled=True)
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,continued_canvas_focus,"Cancel did not restore the exact outcome editor control.")
        ui.wait(process,lambda:ui.has_status(window,"Unsaved edits"),
                "Cancelling one field hid the remaining unsaved draft edit.")
        ui.activate(process,window,keyboard,"Open full editor")
        kept_when=ui.wait(process,lambda:ui.field(window,"When"),"Full editor did not reopen.")
        if ui.value(kept_when)!=temporary_condition:
            raise Failed("Cancelling the outcome edit discarded the independent condition edit.")
        kept_outcome=ui.wait(process,lambda:ui.field(window,"Expected outcome"),"Expected outcome did not reopen.")
        if ui.value(kept_outcome)!=row["outcome"]:
            raise Failed("Cancelling the outcome edit did not restore its saved wording.")
        persisted=draft_read(workspace,"read_draft",{
            **scope,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]})
        if persisted.get("state")!="saved_case" or persisted["record"]["case"]!=row or persisted["record"]["receipt"]!=saved["receipt"]:
            raise Failed("Cancelling one field changed the exact persisted case or receipt.")
        replace_canvas_field("When",row["condition"])
        activate_editor_mode("Use standard editor")
        print("PRODUCTBRAIN_ORDINARY_READ_FIRST_UNSAVED_PASS",flush=True)
        open_review()
        # Settings hides the actual mounted review. Verify it does not restore
        # its cached passage or silently let a fresh owner read stand in for it.
        ui.activate(process,window,keyboard,"Settings")
        ui.wait(process,lambda:text_node("Workspace settings",{"heading"}),
                "Settings did not open from the saved-case review.")
        settings_before={p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}
        config_opener="Read local recovery configuration"
        ui.activate(process,window,keyboard,config_opener)
        def config_heading():
            node=text_node("Local recovery configuration",{"heading"})
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
            return None
        ui.wait(process,config_heading,"Recovery configuration did not focus its exact heading.")
        ui.wait(process,lambda:ui.has_status(window,"Read-only configuration. No workspace or backup was inspected."),
                "Recovery configuration did not disclose its exact read-only boundary.")
        config_roles={"paragraph","text","static","label","description value","definition","list item"}
        def config_value(wording):
            root=doc()
            regions=[node for node in ui.nodes(root) if ui.label(node)=="Local recovery configuration" and
                     node.getRoleName() in {"region","section","grouping","landmark","panel"} and
                     ui.has(node,api.STATE_VISIBLE)] if root else []
            if len(regions)!=1:return None
            for node in ui.nodes(regions[0]):
                if node.getRoleName() not in config_roles or not ui.has(node,api.STATE_VISIBLE):continue
                if ui.label(node)==wording:return node
                try:
                    if ui.value(node).strip()==wording:return node
                except Unsupported:pass
            return None
        for wording in ("Manifest format 1","128 MiB","Closed workspace only","New private directory only","No current authority is restored."):
            ui.wait(process,lambda:config_value(wording),"Installed recovery configuration omitted exact implementation contract.")
        def config_command():
            root=doc()
            if root is None:return None
            matches=[node for node in ui.nodes(root) if ui.label(node)=="Read-only recovery command" and
                     ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)]
            return matches[0] if len(matches)==1 else None
        command_node=ui.tab_to(process,window,keyboard,config_command,"Read-only recovery command",required=True)
        def exact_config_command():
            node=config_command()
            if node is None or node!=command_node:return None
            node.clearCache()
            if not ui.has(node,api.STATE_FOCUSED) or not ui.has(node,api.STATE_SHOWING):return None
            def words(child):
                try:return " ".join(ui.value(child).split())
                except Unsupported:return ui.label(child)
            expected="printf '%s\\n' '{\"choice\":\"inspect_configuration\"}' | /path/to/productbrain-engine --workspace-recovery"
            leaves=(words(child) for child in ui.nodes(node) if child!=node and child.getChildCount()==0 and ui.has(child,api.STATE_VISIBLE))
            return node if expected in (words(node)," ".join(" ".join(leaves).split())) else None
        ui.wait(process,exact_config_command,"The exact read-only recovery command was not focused and visible.")
        keyboard.key("Escape")
        def config_return():
            node=ui.button(window,config_opener,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
            return None
        ui.wait(process,config_return,"Recovery configuration did not return to its exact Settings opener.")
        if {p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}!=settings_before:
            raise Failed("Reading recovery configuration altered a workspace journal.")
        print("PRODUCTBRAIN_ORDINARY_RECOVERY_CONFIGURATION_PASS",flush=True)
        keyboard.key("Escape")
        ui.wait(process,lambda:ui.button(window,"Read case and citation",enabled=True),
                "Returning from Settings did not preserve an explicitly readable selection.")
        if text_node("What the source says",{"heading"}) is not None:
            raise Failed("Returning from Settings displayed the cached passage.")
        citation_field=ui.wait(process,lambda:ui.field(window,"Exact citation"),
                               "The preserved exact citation field is unavailable.")
        if ui.value(citation_field)!=reference:
            raise Failed("Returning from Settings changed the selected citation.")
        ui.activate(process,window,keyboard,"Read case and citation")
        ui.wait(process,lambda:text_node("What the source says",{"heading"}),
                "Explicit review did not reopen the reviewed source.")
        # WebKit exposes preformatted content as focusable text or static
        # children, not a paragraph. Require the real named quotation region.
        label="Current cited source text"
        def current_quote():
            root=doc()
            return next((node for node in ui.nodes(root) if ui.label(node)==label and
                         ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None) if root else None
        quote=ui.tab_to(process,window,keyboard,current_quote,label,required=True)
        def words(node):
            try:
                return " ".join(ui.value(node).split())
            except Unsupported:
                return ui.label(node)
        expected=" ".join(raw.decode("ascii").split())
        leaves=(words(node) for node in ui.nodes(quote) if node!=quote and
                node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
        if words(quote)!=expected and " ".join(" ".join(leaves).split())!=expected:
            raise Failed("The focused review quotation did not expose the exact source wording.")
        received=draft_read(workspace,"read_draft",{
            **scope,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]})
        if received.get("state")!="saved_case" or received["record"]["receipt"]!=saved["receipt"] or received["record"]["case"]!=row:
            raise Failed("Returning to the saved-case review changed the saved case or receipt.")
        print("PRODUCTBRAIN_ORDINARY_SAVED_CASE_REENTRY_PASS",flush=True)
        # Ordinary Artifact Studio: exact selected saved case + private source,
        # no new recipient or policy authority. Closed native select uses the
        # already-qualified keyboard sequence; headings/status verify effects.
        import json
        artifact_paths=[workspace/name for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3")]
        artifact_before=[path.read_bytes() for path in artifact_paths]
        ui.activate(process,window,keyboard,"Preview a brief")
        def artifact_audience():
            candidates=combos("Audience")
            return candidates[0] if len(candidates)==1 else None
        def switch_audience(steps):
            try:
                ui.tab_to(process,window,keyboard,artifact_audience,"Audience",required=True)
            except (Failed,Unsupported):
                # Fixed-name, role/state only diagnostic; never emit any
                # private prepared text or other control labels.
                root=doc()
                if root is not None:
                    named={}
                    summary={"empty":0,"exact":0,"other":0}
                    for node in ui.nodes(root):
                        role,caption=node.getRoleName(),ui.label(node)
                        if caption=="Audience":
                            named[role]=named.get(role,0)+1
                        if role in combo_roles:
                            summary["empty" if not caption else "exact" if caption=="Audience" else "other"]+=1
                    print(f"Artifact Audience diagnostic: exact-name roles={named}; combo-name counts={summary}",flush=True)
                raise
            for _ in range(abs(steps)):
                keyboard.key("Down" if steps>0 else "Up")
            keyboard.key("Tab")
        def quote_checkbox():
            return text_node("Include the exact source quotation",{"check box"})
        def brief_payload():
            return ui.field(window,"Prepared brief")
        def prepare_artifact(audience,required,*,approved_basis=False):
            ui.activate(process,window,keyboard,"Prepare brief")
            heading=audience+(" brief · local artifact" if approved_basis else " brief · unapproved draft")
            def focused_heading():
                node=text_node(heading,{"heading"})
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):
                        return node
                return None
            ui.wait(process,focused_heading,"Prepared brief heading did not receive native focus.")
            field=ui.wait(process,brief_payload,"Exact prepared brief text is unavailable.")
            body=ui.value(field)
            if any(value not in body for value in (
                    *(("Recorded approved intent · private QA context only","Fulfillment of protections") if approved_basis else
                      ("Unapproved · context only","Protected outcomes have not been checked.")),
                    row["condition"],reference,*required)):
                raise Failed("The ordinary private artifact lost exact context or a limitation.")
            return body
        def expect_blocked_artifact(reason):
            ui.wait(process,lambda:ui.has_status(window,reason),"Blocked audience reason was not exposed.")
            if brief_payload() is not None or quote_checkbox() is not None or ui.button(window,"Prepare brief",enabled=True) is not None:
                raise Failed("An unavailable audience retained a private payload or preparation action.")
        switch_audience(4) # blank → Coding agent → Engineering → Design → QA
        checkbox=ui.tab_to(process,window,keyboard,quote_checkbox,"Include the exact source quotation",required=True)
        if ui.has(checkbox,api.STATE_CHECKED):
            raise Failed("An exact quotation was included without explicit selection.")
        # X11's case-sensitive keysym is "space" (0x20), not "Space"
        # (NoSymbol). Prove the deliberate opt-in on the same live control
        # before proceeding; do not infer it from a successful key command.
        keyboard.key("space")
        def opted_in():
            current=quote_checkbox()
            if current is None or current!=checkbox:
                return None
            current.clearCache()
            return current if ui.has(current,api.STATE_CHECKED) and ui.has(current,api.STATE_FOCUSED) else None
        ui.wait(process,opted_in,"Exact native quotation selection did not become checked and focused.")
        private_qa=prepare_artifact("QA",["Build and proof: No build or proof was selected."])
        prefix="Source quotation (JSON string; line endings preserved): "
        exact_encoded=json.dumps(raw.decode("ascii"))
        encoded=private_qa.rpartition(prefix)[2] if private_qa.count(prefix)==1 else ""
        try:
            decoded=json.loads(encoded)
        except ValueError:
            decoded=None
        if (exact_encoded not in private_qa or not isinstance(decoded,str)
                or decoded.encode("utf-8")!=raw):
            # Shape only, never emit private payload/quote. No whitespace
            # or CRLF normalization is allowed to satisfy the exact bytes.
            print(f"Private QA quote diagnostic: prefix_present={prefix in private_qa}; "
                  f"omitted={'Source quotation omitted.' in private_qa}; "
                  f"encoded_length={len(encoded)}; expected_length={len(exact_encoded)}; "
                  f"decoded_exact={isinstance(decoded,str) and decoded.encode('utf-8')==raw}",flush=True)
            raise Failed("The private QA artifact did not preserve exact quoted source bytes.")
        local_approval="Local preview approved · not product approval or release"
        ui.activate(process,window,keyboard,"Approve this local preview")
        ui.wait(process,lambda:ui.has_status(window,local_approval),"QA local approval did not appear.")
        switch_audience(1) # QA → Investor
        public_reason="No separately reviewed public wording is available for this revision. Material caveats, protections and unknowns must be reviewed for this audience; private draft text and source citations cannot be used as public copy. Nothing has been prepared or authorized for this audience."
        expect_blocked_artifact(public_reason)
        if ui.has_status(window,local_approval):
            raise Failed("QA preview approval survived the audience change.")
        switch_audience(-2) # Investor → Design
        checkbox=ui.wait(process,quote_checkbox,"Design quotation choice did not return.")
        if ui.has(checkbox,api.STATE_CHECKED) or brief_payload() is not None:
            raise Failed("Design inherited the previous private quotation or output.")
        prepare_artifact("Design",["Actor and journey: Saved case:",
            "Access states: Access and denial states outside this saved case were not reviewed.",
            "Accessibility: No accessibility requirements or verification were selected.",
            "Source quotation omitted."])
        switch_audience(4) # Design → Leadership
        prepare_artifact("Leadership",["Trade-off: No alternative or trade-off was reviewed.",
            "Evidence gap: The inspected citation is context only.",
            "Source quotation omitted."])
        switch_audience(1) # Leadership → Marketing
        expect_blocked_artifact(public_reason)
        switch_audience(-7) # Marketing → Coding agent
        expect_blocked_artifact("An unapproved saved draft does not establish an allowed action or a reviewed implementation packet. No agent request or task has been prepared.")
        keyboard.key("Escape")
        def focused_brief_opener():
            node=ui.button(window,"Preview a brief",enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,focused_brief_opener,"Artifact Escape did not restore its exact opener.")
        unchanged=draft_read(workspace,"read_draft",{
            **scope,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"]})
        if unchanged!=received or artifact_before!=[path.read_bytes() for path in artifact_paths]:
            raise Failed("The local artifact preview unexpectedly changed the saved draft or evidence bytes.")
        print("PRODUCTBRAIN_ORDINARY_PRIVATE_ARTIFACT_ROLES_PASS",flush=True)
        ui.activate(process,window,keyboard,"Prepare a baseline")
        owner_fields={"What must stay true":"Paid editors keep existing access.",
                      "Who or what is excluded":"Disposable exclusion review.",
                      "Unresolved questions":"Disposable question review."}
        protection=owner_fields["What must stay true"]
        for label,content in owner_fields.items():
            select_item("What is recorded: "+label,1)
            ui.owner_field_edit(process,window,keyboard,label,content,authorized_values=owner_fields)
        # Enter the fixed UTC fixture in the ordinary accessible text field.
        date="2020-01-02T03:04:05"
        ui.fill(process,window,keyboard,"Applies from (UTC)",date,
                authorized_values={"Applies from (UTC)":date})
        select_item("Stops applying",2)
        ui.activate(process,window,keyboard,"Review approval")
        ui.wait(process,lambda:ui.button(window,"Approve this baseline",enabled=True),
                "Valid baseline never offered deliberate approval")
        ui.activate(process,window,keyboard,"Back to edit")
        for label,content in owner_fields.items():
            ui.owner_field_edit(process,window,keyboard,label,content,expected=content,authorized_values=owner_fields)
        # Preserve the original accepted receipt's none/unknown boundaries.
        select_item("What is recorded: Who or what is excluded",1)
        select_item("What is recorded: Unresolved questions",2)
        ui.activate(process,window,keyboard,"Review approval")
        ui.wait(process,lambda:ui.button(window,"Approve this baseline",enabled=True),
                "Original baseline boundaries did not return")
        if success() is not None or approval_db.exists():
            raise Failed("Approval success or storage observed before deliberate activation.")
        ui.activate(process,window,keyboard,"Approve this baseline")
        ui.wait(process,success,"Explicit approval did not record a baseline")
        private_capture(capture_dir,keyboard,"01-approved-baseline")
        ui.tab_to(process,window,keyboard,lambda:ui.button(window,"Show approval receipt",enabled=True),
                  "Show approval receipt",required=True)
        keyboard.key("Return")
        ui.wait(process,lambda:ui.button(window,"Hide approval receipt",enabled=True),
                "Receipt disclosure did not expand through the visible ordinary control")
        def receipt_text():
            root=doc()
            if root is not None:
                for node in ui.nodes(root):
                    if (not ui.has(node,api.STATE_VISIBLE) or
                            node.getRoleName() not in {"paragraph","static","text","label"}):
                        continue
                    value=ui.label(node)
                    if not value:
                        try:
                            value=ui.value(node).strip()
                        except Unsupported:
                            continue
                    if re.fullmatch(r"[0-9a-f]{32}",value):
                        return value
            return None
        visible=ui.wait(process,receipt_text,"The recorded receipt was not visible after disclosure")

        def require_text(text,*equivalent_accessible_labels):
            exact_labels=(text,*equivalent_accessible_labels)
            roles={"paragraph","static","text","label","description term","description value","term","definition","list item"}
            def present():
                root=doc()
                if root is not None:
                    for node in ui.nodes(root):
                        if node.getRoleName() not in roles or not ui.has(node,api.STATE_VISIBLE):
                            continue
                        if ui.label(node) in exact_labels:
                            return True
                        try:
                            if ui.value(node).strip() in exact_labels:
                                return True
                        except Unsupported:
                            pass
                return None
            ui.wait(process,present,f"Installed comparison did not expose: {text}")

        def require_surface_text(scope,label,phase):
            roles={"paragraph","static","text","label","description term","description value","term","definition","list item"}
            containers={"section","panel","landmark","grouping","region","article","filler"}
            normalized=" ".join(label.split())
            def words(node):
                try:return " ".join(ui.value(node).split())
                except Unsupported:return ui.label(node)
            def present():
                root=doc()
                areas=[]
                for node in ui.nodes(root) if root else ():
                    if node.getRoleName() not in containers:continue
                    node.clearCache()
                    if ui.label(node)==scope and ui.has(node,api.STATE_VISIBLE):areas.append(node)
                for area in areas:
                    for node in ui.nodes(area):
                        if node.getRoleName() not in roles:continue
                        node.clearCache()
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        if normalized in (ui.label(node),words(node)):return node
                        leaves=(words(item) for item in ui.nodes(node) if item!=node and item.getChildCount()==0 and ui.has(item,api.STATE_VISIBLE))
                        if " ".join(" ".join(leaves).split())==normalized:return node
                return None
            ui.wait(process,present,"Exact named surface text missing: "+phase)

        def check_history(*,read_decision=False):
            ui.activate(process,window,keyboard,"Approval history")
            ui.wait(process,lambda:text_node("Approved baseline 1",{"heading"}),"Approval history omitted baseline 1")
            require_text("Past approvals are kept here even if their evidence changes. This list does not establish what applies now.")
            show="Show receipt for baseline 1"
            ui.activate(process,window,keyboard,show)
            ui.wait(process,lambda:ui.button(window,"Hide receipt for baseline 1",enabled=True),
                    "History disclosure did not expand")
            if ui.wait(process,receipt_text,"Approval history did not reveal the receipt")!=visible:
                raise Failed("Approval history receipt differs from the approval.")
            if capture_dir is not None and not (capture_dir/"03-approval-history.png").exists():
                private_capture(capture_dir,keyboard,"03-approval-history")
            if text_node("Approved baseline 2",{"heading"}) is not None:
                raise Failed("A comparison or draft save created a second approval.")
            if read_decision:
                ui.activate(process,window,keyboard,"Read decision for baseline 1")
                require_text("Historical decision. It does not establish what applies now.")
                require_text(row["outcome"])
                require_text(protection)
                button=ui.button(window,"Hide decision for baseline 1",enabled=True)
                if button is None or not ui.has(button,api.STATE_FOCUSED):
                    raise Failed("Opening recorded wording moved focus away from its disclosure.")
                print("PRODUCTBRAIN_ORDINARY_ARCHIVED_DECISION_PASS",flush=True)
            ui.activate(process,window,keyboard,"Close approval history")

        def check_packet(*, expected_check=None):
            ui.activate(process,window,keyboard,"Preview approved implementation packet")
            ui.wait(process,lambda:text_node("Implementation packet",{"heading"}),"No ordinary approved packet preview")
            for value in ("Local preview · Approved baseline 1. The saved proposal is not included. Nothing was sent.",
                          row["outcome"],protection,"Open questions are unknown."):
                require_text(value)
            if expected_check is None:
                require_text("No single reviewed set of build checks is available. Do not infer one.")
            else:
                require_text("Persists after the change")
                require_text("10")
                private_capture(capture_dir,keyboard,"04-implementation-packet")
                # Export reviewed expectations from the same ordinary packet;
                # not the observed pilot, an agent grant or new approval.
                from tempfile import TemporaryDirectory
                from engine.python.approval_owner import ApprovalOwner
                from engine.python.local_artifact_document import LocalArtifactDocument
                from verify_reviewed_contract_files import verify_reviewed_contract_files
                protected={path.name:path.read_bytes() for path in workspace.glob("*.sqlite3")}
                info=workspace.stat()
                witness=LocalArtifactDocument(ApprovalOwner(workspace,workspace_identity=f"{info.st_dev:x}:{info.st_ino:x}",session="f"*32))
                with TemporaryDirectory(prefix="Owner-checked-contracts-",dir=Path(os.environ["HOME"])) as temp:
                    folder=Path(temp).resolve(strict=True)
                    ui.activate(process,window,keyboard,"Save build checks to a file")
                    formats=(("engineering-markdown","engineering","Markdown","ProductBrain-checks.md"),
                             ("coding-agent-json","coding-agent","JSON","ProductBrain-checks.json"),
                             ("qa-csv","qa","CSV","ProductBrain-checks.csv"))
                    for index,(fmt,audience,name,filename) in enumerate(formats):
                        if index:select_item("Contract format",1)
                        ui.activate(process,window,keyboard,"Prepare checked contract")
                        ui.wait(process,lambda:text_node("Review private checked contract",{"heading"}),"Native typed contract preview unavailable.")
                        require_text("Expected: 10 seats")
                        require_text("Forbidden: Any count other than 10 seats")
                        exact=witness.prepare({**scope,"kind":"reviewed_check_contract","draft":latest["draft"],
                            "revision":latest["revision"],"receipt":latest["receipt"],"baseline_receipt":visible,
                            "baseline_version":1,"citation":{"reference":reference,"start_line":None,"end_line":None},
                            "check_receipt":expected_check,"format":fmt,"audience":audience})
                        if exact.get("state")!="document_preview":raise Failed("Independent exact checked contract could not be reconstructed.")
                        select_native_artifact_folder(ui,process,window,keyboard,folder,name,trigger="Save reviewed contract…")
                        ui.wait(process,lambda:ui.has_status(window,f"Saved {filename} privately. Nothing was executed or sent."),
                                "Native private checked file did not save.")
                        path=folder/filename
                        details=path.lstat()
                        import stat
                        if (not stat.S_ISREG(details.st_mode) or stat.S_IMODE(details.st_mode)!=0o600
                                or details.st_uid!=os.geteuid() or details.st_nlink!=1 or details.st_size>65536
                                or sha256(path.read_bytes()).hexdigest()!=exact["digest"]):
                            raise Failed("Native checked contract was not the exact owner-reviewed private file.")
                    try:
                        verify_reviewed_contract_files(folder/"ProductBrain-checks.md",folder/"ProductBrain-checks.json",folder/"ProductBrain-checks.csv",spreadsheet=True)
                    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):
                        raise Failed("Native checked contract readers did not preserve the same literal scope and typed seat inequality.") from None
                    originals={path.name:path.read_bytes() for path in folder.iterdir()}
                    ui.activate(process,window,keyboard,"Prepare checked contract")
                    ui.wait(process,lambda:text_node("Review private checked contract",{"heading"}),"Native duplicate contract preview unavailable.")
                    select_native_artifact_folder(ui,process,window,keyboard,folder,"CSV",trigger="Save reviewed contract…")
                    ui.wait(process,lambda:ui.has_status(window,"No copy confirmed. Choose an empty private folder and prepare a fresh review."),
                            "Native checked contract overwrote an existing file.")
                    if originals!={path.name:path.read_bytes() for path in folder.iterdir()}:
                        raise Failed("Checked contract replay changed prior private files.")
                    ui.activate(process,window,keyboard,"Hide checked contract")
                if protected!={path.name:path.read_bytes() for path in workspace.glob("*.sqlite3")}:
                    raise Failed("Checked contract export changed the approved owner or build evidence journals.")
                print("PRODUCTBRAIN_ORDINARY_REVIEWED_CHECK_CONTRACTS_PASS",flush=True)
            ui.activate(process,window,keyboard,"Show citation and receipts")
            require_text(visible)
            require_text(reference,f"{reference} · Whole source")
            ui.activate(process,window,keyboard,"Open exact citation")
            ui.wait(process,lambda:text_node("Owner review.txt",{"heading"}),
                    "Packet did not reopen its exact source.")
            # WebKit exposes preformatted text as a focusable region with
            # a text interface or static leaves rather than a paragraph.
            quote_label="Cited source text"
            def quote_region():
                root=doc()
                if root is None:
                    return None
                return next((node for node in ui.nodes(root) if ui.label(node)==quote_label and
                             ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None)
            quote=ui.tab_to(process,window,keyboard,quote_region,quote_label,required=True)
            def words(node):
                try:
                    return " ".join(ui.value(node).split())
                except Unsupported:
                    return ui.label(node)
            expected=" ".join(raw.decode("ascii").split())
            leaves=(words(node) for node in ui.nodes(quote) if node!=quote and
                    node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
            if words(quote)!=expected and " ".join(" ".join(leaves).split())!=expected:
                raise Failed("The focused packet citation did not expose the exact source wording.")
            if ui.button(window,"Compare with previous revision") is not None:
                raise Failed("Packet citation offered a different evidence revision.")
            keyboard.key("Escape")
            def restore_citation():
                node=ui.button(window,"Open exact citation",enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):
                        return node
                return None
            ui.wait(process,restore_citation,"Closing the citation did not restore the exact packet opener.")
            print("PRODUCTBRAIN_ORDINARY_PACKET_CITATION_PASS",flush=True)

            if expected_check is not None:
                require_text(expected_check)
            keyboard.key("Escape")
            ui.wait(process,lambda:ui.button(window,"Preview approved implementation packet",enabled=True),
                    "Packet did not return to Product Diff")
            def focus_return():
                node=ui.button(window,"Preview approved implementation packet",enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):
                        return node
                return None
            ui.wait(process,focus_return,"Packet preview did not restore native focus")

        def compare(expected, revision, outcome, inspect_packet=False):
            ui.activate(process,window,keyboard,"Compare with approved baseline")
            ui.wait(process,lambda:text_node("Product Diff",{"heading"}),"Product Diff heading was not exposed")
            for text in (expected, "Approved baseline 1", f"Proposed · Draft {revision}",
                         row["outcome"], outcome, protection,
                         "Whether the proposal preserves these outcomes is unverified.",
                         "Other customer outcomes have not been classified.",
                         "Read-only comparison. The proposed change is not approved."):
                require_text(text)
            if inspect_packet:
                raw_paths=tuple(workspace/name for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"))
                raw_before=tuple(path.read_bytes() for path in raw_paths)
                raw_opener="Compare exact saved revisions"
                ui.activate(process,window,keyboard,raw_opener)
                ui.wait(process,lambda:text_node("Exact saved revisions",{"heading"}),"Exact raw comparison heading did not open.")
                def raw_table():
                    root=doc()
                    return ui.find(root,"Exact saved revisions",{"table"}) if root else None
                table=ui.wait(process,raw_table,"Exact raw revision semantic table was not available.")
                for value in ("Earlier draft 1",f"Selected draft {revision}",FIELDS["Expected outcome"],outcome):
                    def raw_value():
                        current=raw_table()
                        for node in ui.nodes(current) if current is not None else ():
                            if not ui.has(node,api.STATE_VISIBLE):continue
                            if ui.label(node)==value:return node
                            try:
                                if ui.value(node).strip()==value:return node
                            except Unsupported:pass
                        return None
                    ui.wait(process,raw_value,"Raw table did not show the exact paired draft value.")
                if ui.button(window,"Preview approved implementation packet") is not None or text_node(expected,{"paragraph","text","static","label"}) is not None:
                    raise Failed("Raw comparison still offered semantic-impact actions or summary.")
                keyboard.key("Escape")
                def raw_focus():
                    node=ui.button(window,raw_opener,enabled=True)
                    if node is None:return None
                    node.clearCache()
                    return node if ui.has(node,api.STATE_FOCUSED) else None
                ui.wait(process,raw_focus,"Returning from exact raw comparison lost its opener.")
                if tuple(path.read_bytes() for path in raw_paths)!=raw_before:
                    raise Failed("Raw comparison mutated an exact ordinary owner store.")
                print("PRODUCTBRAIN_ORDINARY_PRODUCT_DIFF_RAW_PASS",flush=True)
                ui.activate(process,window,keyboard,"Review impact basis")
                for label,value in (("exact changed wording","Saved outcome wording changes under the same recorded condition. Customer effects are not verified."),
                                    ("unaffected unknown","Not established for any customer group."),
                                    ("fulfillment unknown","Fulfillment by this proposal is not verified."),
                                    ("recorded protection",protection)):
                    require_surface_text("Product Diff impact review",value,label)
                source_button="Read approved source 1"
                ui.activate(process,window,keyboard,source_button)
                def original_impact_source():
                    root=doc()
                    if root is None:return None
                    region=next((node for node in ui.nodes(root) if ui.label(node)=="Exact impact source text"
                                 and ui.has(node,api.STATE_VISIBLE)),None)
                    if region is None:return None
                    def exact_words(node):
                        try:return " ".join(ui.value(node).split())
                        except Unsupported:return ui.label(node)
                    expected_words=" ".join(raw.decode().split())
                    leaves=(exact_words(node) for node in ui.nodes(region) if node!=region and node.getChildCount()==0
                            and ui.has(node,api.STATE_VISIBLE))
                    return region if expected_words in (exact_words(region)," ".join(" ".join(leaves).split())) else None
                ui.wait(process,original_impact_source,"Impact review did not reopen its exact approved source.")
                keyboard.key("Escape")
                def impact_focus(label):
                    node=ui.button(window,label,enabled=True)
                    if node is not None:
                        node.clearCache()
                        if ui.has(node,api.STATE_FOCUSED):return node
                    return None
                ui.wait(process,lambda:impact_focus(source_button),"Impact evidence did not return to its exact opener.")
                ui.activate(process,window,keyboard,"Close impact review")
                ui.wait(process,lambda:impact_focus("Review impact basis"),"Impact review did not return to Product Diff.")
                if tuple(path.read_bytes() for path in raw_paths)!=raw_before:
                    raise Failed("Impact review mutated saved draft, approval or evidence.")
                private_capture(capture_dir,keyboard,"02-product-diff")
                check_packet()
                # Ordinary Escape has already restored the exact packet
                # launcher. Recheck the scoped comparison, not the packet
                # (which intentionally never showed the saved proposal).
                ui.wait(process,lambda:text_node("Product Diff",{"heading"}),
                        "Returning from the packet did not expose Product Diff.")
                for text in ("Approved baseline 1",f"Proposed · Draft {revision}",row["outcome"],outcome,
                             "Whether the proposal preserves these outcomes is unverified."):
                    require_text(text)
                print("PRODUCTBRAIN_ORDINARY_PACKET_DIFF_RETURN_PASS",flush=True)
                ui.activate(process,window,keyboard,"Preview approved implementation packet")
                ui.activate(process,window,keyboard,"Review pasted wording")
                ui.wait(process,lambda:text_node("Proposal unavailable",{"heading"}),
                        "Stale proposal did not settle to the inaccessible state")
                if (ui.button(window,"Use in draft") is not None or
                        ui.field(window,"Proposed outcome") is not None or
                        ui.button(window,"Stage wording for review") is not None):
                    raise Failed("A stale revision still offered proposal staging or adoption.")
                keyboard.key("Escape")
                ui.activate(process,window,keyboard,"Close implementation packet")
            ui.activate(process,window,keyboard,"Close Product Diff")

        ui.activate(process,window,keyboard,"Back to comparison")
        audience_paths=artifact_paths+[approval_db]
        audience_before=[path.read_bytes() for path in audience_paths]
        ui.activate(process,window,keyboard,"Preview a brief")
        switch_audience(4) # blank → QA
        ui.activate(process,window,keyboard,"Load exact approved decision")
        ui.wait(process,lambda:ui.button(window,"Load exact approved decision") is None,"Approved decision did not load.")
        checkbox=ui.tab_to(process,window,keyboard,quote_checkbox,"Include the exact source quotation",required=True)
        keyboard.key("space")
        ui.wait(process,lambda:ui.has(quote_checkbox(),api.STATE_CHECKED),"QA quote not selected.")
        bound_qa=prepare_artifact("QA",[visible,protection,row["outcome"],"Exclusion · none: Coverage: none","Open question · unknown: Coverage: unknown"],approved_basis=True)
        if exact_encoded not in bound_qa:
            raise Failed("Approved QA preview lost the exact CRLF quotation.")
        ui.activate(process,window,keyboard,"Approve this local preview")
        ui.wait(process,lambda:ui.has_status(window,local_approval),"Approved decision QA local approval did not appear.")
        # Actual native owner-confirmed files, not an HTML string or browser
        # bridge. Use one private nonce folder under this isolated HOME.
        import stat
        import subprocess
        from tempfile import TemporaryDirectory
        from html.parser import HTMLParser
        with TemporaryDirectory(prefix="Owner-document-copies-",dir=Path(os.environ["HOME"])) as destination:
            folder=Path(destination).resolve(strict=True)
            ui.activate(process,window,keyboard,"Save approved decision to a file")
            def document_quote():return text_node("Include source quotation in file",{"check box"})
            ui.tab_to(process,window,keyboard,document_quote,"Include source quotation in file",required=True)
            keyboard.key("space")
            ui.wait(process,lambda:ui.has(document_quote(),api.STATE_CHECKED),"Document source quotation was not explicitly selected.")
            # Independent disposable read-only reconstruction of the exact
            # approved bytes (the renderer never supplies the exported bytes).
            from engine.python.approval_owner import ApprovalOwner
            from engine.python.local_artifact_document import LocalArtifactDocument
            info=workspace.stat()
            witness_owner=ApprovalOwner(workspace,workspace_identity=f"{info.st_dev:x}:{info.st_ino:x}",session="f"*32)
            witness=LocalArtifactDocument(witness_owner)
            def prepare_document(format_name):
                ui.activate(process,window,keyboard,"Prepare approved document")
                ui.wait(process,lambda:text_node(f"Review private {format_name} document",{"heading"}),
                        "Exact approved document preview did not open.")
                require_surface_text("Reviewed document contents","Intended outcome: "+row["outcome"],"native document outcome")
                require_surface_text("Reviewed document contents","Protected existing behavior: "+protection,"native document protection")
                prepared=witness.prepare({**scope,"draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"],
                    "baseline_receipt":visible,"baseline_version":1,"citation":{"reference":reference,"start_line":None,"end_line":None},
                    "audience":"qa","format":"html" if format_name=="HTML" else "markdown","include_quote":True})
                if prepared.get("state")!="document_preview":raise Failed("Exact read-only expected document could not be reconstructed.")
                return prepared["digest"]
            prepare_document("HTML")
            select_native_artifact_folder(ui,process,window,keyboard,folder,"HTML",cancel=True)
            ui.wait(process,lambda:ui.has_status(window,"No file saved."),"Cancel did not return without save.")
            if list(folder.iterdir()):raise Failed("Cancelling the document chooser wrote a file.")
            for format_name,filename in (("HTML","ProductBrain-brief.html"),("Markdown","ProductBrain-brief.md")):
                if format_name=="Markdown":select_item("Document format",1)
                expected_digest=prepare_document(format_name)
                select_native_artifact_folder(ui,process,window,keyboard,folder,format_name)
                ui.wait(process,lambda:ui.has_status(window,f"Saved {filename} in the selected private folder. Nothing was sent."),
                        "Native document save did not return an exact success state.")
                path=folder/filename
                info=path.lstat()
                if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600
                        or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_size>65536):
                    raise Failed("The native document is not an exact private local file.")
                raw_file=path.read_bytes()
                if sha256(raw_file).hexdigest()!=expected_digest:
                    raise Failed("Native file bytes differ from the exact independently reconstructed reviewed document.")
                if str(workspace).encode() in raw_file or str(folder).encode() in raw_file:
                    raise Failed("A private workspace or destination path escaped into the exported document.")
                if format_name=="HTML":
                    class OfflineParser(HTMLParser):
                        def __init__(self):
                            super().__init__();self.links=[];self.active=False
                        def handle_starttag(self,tag,attrs):
                            values=dict(attrs)
                            if tag in {"script","iframe","object","embed","link","img","form"} or "src" in values:
                                self.active=True
                            if "href" in values:self.links.append(values["href"])
                    parsed=OfflineParser();parsed.feed(raw_file.decode("utf-8"))
                    if parsed.active or not parsed.links or any(not value.startswith("#source-") for value in parsed.links) or b"default-src 'none'" not in raw_file:
                        raise Failed("The native HTML file is not offline and limited to internal citations.")
                parsed=subprocess.run(["pandoc","-f","html" if format_name=="HTML" else "gfm","-t","plain",str(path)],
                       capture_output=True,text=True,timeout=10,check=True)
                normalized=" ".join(parsed.stdout.split())
                for expected in (row["outcome"],protection,"Explicitly none recorded by owner",
                                 "Unresolved question: Not established","not necessarily verbatim support",
                                 "fulfillment of protected behavior","are unverified",reference):
                    if expected not in normalized:raise Failed("Native document lost exact reviewed intent, protection, citation or explicit uncertainty.")
            before_files={path.name:path.read_bytes() for path in folder.iterdir()}
            prepare_document("Markdown")
            select_native_artifact_folder(ui,process,window,keyboard,folder,"Markdown")
            ui.wait(process,lambda:ui.has_status(window,"No confirmed copy. Choose an empty private folder and prepare the current review again."),
                    "An existing private copy was not refused.")
            if before_files!={path.name:path.read_bytes() for path in folder.iterdir()}:
                raise Failed("Document replay overwrote a prior file or left additional private output.")
            if set(before_files)!={"ProductBrain-brief.html","ProductBrain-brief.md"}:
                raise Failed("Unexpected private output inventory.")
            ui.activate(process,window,keyboard,"Hide file export")
        if audience_before!=[path.read_bytes() for path in audience_paths]:raise Failed("Document export changed the underlying owner approval or evidence.")
        print("PRODUCTBRAIN_ORDINARY_APPROVED_DOCUMENT_EXPORT_PASS",flush=True)
        switch_audience(1)
        if ui.has_status(window,local_approval) or brief_payload() is not None or quote_checkbox() is not None:
            raise Failed("Unreviewed investor wording inherited a private artifact.")
        literals=(("Investor title","Invitation policy review"),
                  ("Investor outcome","Invitees may comment without adding a paid seat"),
                  ("Investor condition","Guests with a newly issued invitation"),
                  ("Investor protection0","Existing users on paid editing plans retain their editing access"),
                  ("Investor exclusion","Owner identifies no exclusions for this selected decision; effects outside described cohort remain unverified"),
                  ("Investor unknown","Unresolved questions have not been recorded; eligibility for earlier invitations remains unknown"))
        for label,value in literals:
            ui.fill(process,window,keyboard,label,value,authorized_values={label:value},required=True)
        def mapping():
            return text_node("All material wording preserves this exact decision",{"check box"})
        ui.tab_to(process,window,keyboard,mapping,"All material wording preserves this exact decision",required=True)
        keyboard.key("space")
        ui.wait(process,lambda:ui.has(mapping(),api.STATE_CHECKED),"Material mapping not confirmed.")
        ui.activate(process,window,keyboard,"Prepare brief")
        ui.wait(process,lambda:text_node("Investor brief · local artifact",{"heading"}),"Investor local preview missing.")
        public_text=ui.value(ui.wait(process,brief_payload,"Investor prepared brief inaccessible."))
        for private in (reference,saved["draft"],saved["product"],saved["receipt"],row["id"],visible,*raw.decode("ascii").splitlines()):
            if private and private in public_text:
                raise Failed("Private identifiers or quoted bytes escaped into the investor projection.")
        for literal in (*[value for _,value in literals],"Local inspection only. No release is authorized.",
                        "other customer outcomes remain unknown","fulfillment of recorded protections remain unverified"):
            if literal not in public_text:
                raise Failed("Investor projection lost a material reviewed wording or mandatory caveat.")
        if ui.has_status(window,local_approval) or ui.field(window,"Investor title") is not None:
            raise Failed("Investor preview inherited approval or private mapping.")
        ui.activate(process,window,keyboard,"Approve this local preview")
        ui.wait(process,lambda:ui.has_status(window,local_approval),"Investor preview approval did not appear.")
        switch_audience(-1)
        if ui.has_status(window,local_approval) or brief_payload() is not None:
            raise Failed("Investor approval or output survived return to QA.")
        keyboard.key("Escape")
        ui.wait(process,focused_brief_opener,"Investor role Escape did not restore opener.")
        if audience_before!=[path.read_bytes() for path in audience_paths]:
            raise Failed("Audience review changed the exact product approval or stored content.")
        print("PRODUCTBRAIN_ORDINARY_INVESTOR_PREVIEW_BOUNDARY_PASS",flush=True)
        check_history()
        compare("The draft keeps the recorded condition and outcome wording.",1,row["outcome"])
        ui.activate(process,window,keyboard,"Product")
        ui.wait(process,lambda:text_node("Approved decision",{"heading"}),
                "Product Overview reused the empty result from before approval.")
        require_text(row["outcome"])
        require_text("1 cited source passage verified for this approval.")
        ui.activate(process,window,keyboard,"Home")
        ui.activate(process,window,keyboard,"Open decision draft")
        # Product Overview hid the same mounted review, just like Settings.
        # Preserve the selection and explicitly read it before invoking Diff.
        ui.wait(process,lambda:text_node("Review saved case",{"heading"}),
                "Returning from Product Overview did not reopen the saved-case review.")
        if text_node("What the source says",{"heading"}) is not None:
            raise Failed("Returning from Product Overview displayed the cached passage.")
        ui.activate(process,window,keyboard,"Read case and citation")
        ui.wait(process,lambda:text_node("What the source says",{"heading"}),
                "Explicit review after Product Overview did not reopen the source.")
        print("PRODUCTBRAIN_ORDINARY_OVERVIEW_REENTRY_PASS",flush=True)
        print("Installed comparison/history: disclosed receipt and same saved wording, explicit coverage limits.",flush=True)
        # Use the exact approved revision before the independently edited
        # draft below. This is owner-pasted synthetic text, not a Codex reply.
        pasted = "A newly invited guest can add one comment."
        ui.activate(process,window,keyboard,"Compare with approved baseline")
        ui.activate(process,window,keyboard,"Preview approved implementation packet")
        ui.activate(process,window,keyboard,"Review pasted wording")
        ui.wait(process,lambda:text_node("Review pasted wording",{"heading"}),"Pasted wording review did not open")
        ui.owner_field_edit(process,window,keyboard,"Proposed outcome",pasted,authorized_values={"Proposed outcome":pasted})
        ui.activate(process,window,keyboard,"Back to implementation packet")
        ui.activate(process,window,keyboard,"Review pasted wording")
        ui.owner_field_edit(process,window,keyboard,"Proposed outcome",pasted,authorized_values={"Proposed outcome":pasted})
        ui.activate(process,window,keyboard,"Stage wording for review")
        ui.wait(process,lambda:text_node("Review proposed outcome",{"heading"}),"Pasted wording did not reach review")
        for value in ("Pasted wording · Not approved","Approved baseline 1",pasted,row["outcome"],protection):
            require_text(value)
        private_capture(capture_dir,keyboard,"06-pasted-outcome-review")
        keyboard.key("Escape")
        def paste_focus():
            button=ui.button(window,"Review pasted wording",enabled=True)
            if button is not None:
                button.clearCache()
                if ui.has(button,api.STATE_FOCUSED):
                    return button
            return None
        ui.wait(process,paste_focus,"Pasted review did not restore the exact launcher focus")
        keyboard.key("Return")
        ui.wait(process,lambda:text_node("Review proposed outcome",{"heading"}),"Staged wording did not reopen")
        require_text(pasted)
        ui.activate(process,window,keyboard,"Use in draft")
        ui.wait(process,lambda:ui.has_status(window,"Saved to draft · revision 2. Not approved."),
                "Installed review did not confirm exactly one draft-only revision")
        def atlas():
            field=ui.field(window,"Expected outcome")
            if field is not None:
                field.clearCache()
                if ui.has(field,api.STATE_FOCUSED) and ui.value(field)==pasted:
                    return field
            return None
        ui.wait(process,atlas,"Draft adoption did not restore focus to the exact updated outcome")
        replacement=pasted
        print("PRODUCTBRAIN_ORDINARY_PASTED_PROPOSAL_REVIEW_PASS",flush=True)
        open_review()
        compare("The proposed outcome changes. The draft keeps the recorded condition.",2,replacement,inspect_packet=True)
        check_history()
        check_receipt=None
        if build_results:
            ui.activate(process,window,keyboard,"Review build expectations")
            # Closed select navigation already used for the one-case picker.
            def comment_control():
                matches=combos("Guest comment outcome")
                return matches[0] if len(matches)==1 else None
            ui.tab_to(process,window,keyboard,comment_control,"Guest comment outcome",required=True)
            keyboard.key("Down")
            keyboard.key("Tab")
            ui.owner_field_edit(process,window,keyboard,"Expected paid seats","10",
                    authorized_values={"Expected paid seats":"10"})
            ui.activate(process,window,keyboard,"Review build checks")
            ui.wait(process,lambda:ui.button(window,"Approve these checks",enabled=True),
                    "Typed checks were not available for deliberate approval.")
            ui.activate(process,window,keyboard,"Back to edit")
            ui.owner_field_edit(process,window,keyboard,"Expected paid seats","10",expected="10",
                    authorized_values={"Expected paid seats":"10"})
            ui.activate(process,window,keyboard,"Review build checks")
            ui.wait(process,lambda:ui.button(window,"Approve these checks",enabled=True),
                    "Reopened typed checks were not available for deliberate approval.")
            if (workspace/"reviewed-checks-v1.sqlite3").exists() or text_node("Checks approved",{"heading"}):
                raise Failed("The typed checks were recorded before deliberate approval.")
            ui.activate(process,window,keyboard,"Approve these checks")
            ui.wait(process,lambda:text_node("Checks approved",{"heading"}),"Explicit typed check approval did not persist.")
            require_text("A build needs two independent proofs: a comment read-back and a billing record.")
            ui.activate(process,window,keyboard,"Show check receipt")
            ui.wait(process,lambda:ui.button(window,"Hide check receipt",enabled=True),"Check receipt disclosure did not expand.")
            check_receipt=ui.wait(process,receipt_text,"No separate visible check receipt after approval.")
            if check_receipt==visible:
                raise Failed("Check receipt was not separate from baseline approval.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Normal Quit after approval returned an error.")
    finish_baseline_phase("initial-owner-review-and-packet")
    # Cold start the real packaged owner and recheck authority after the
    # ordinary keyboard-authored proposal, not just the React receipt card.
    with owner(workspace,runtime) as send:
        now=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
        active=send("read_baseline",{**scope,"recorded_at":now,"effective_at":now})
        if active.get("receipt")!=visible:
            raise Failed("Cold owner did not return the visible receipt.")
        data=active["selection"]
        metadata=data["metadata"]
        pin=data["basis"]["pins"]
        latest=send("read_draft",None)["record"]
        retained_list=send("list_retained_sources",{"product":scope["product"]})
        retained_exact=send("read_evidence",{"reference":retained["reference"],"start_line":None,"end_line":None})
        if (retained_list.get("state")!="retained_sources" or retained_list.get("partial")
                or len(retained_list.get("rows",[]))!=1
                or retained_list["rows"][0]["reference"]!=retained["reference"]
                or retained_exact.get("passage",{}).get("bytes")!=b64encode(retained_raw).decode("ascii")):
            raise Failed("The exact retained discovery source did not survive discard and restart.")
        print("PRODUCTBRAIN_ORDINARY_RETAINED_DISCOVERY_OWNER_PASS",flush=True)
        from copy import deepcopy
        expected_body=deepcopy(saved["body"])
        next(row for row in expected_body["cases"] if row["id"]==scope["case_id"])["outcome"]=replacement
        history=send("read_baseline_history",scope)
        overview_query={"scope":"current","request":"a"*32}
        overview=send("read_overview",overview_query)
        if (overview.get("product")!=scope["product"] or overview.get("request")!=overview_query["request"]
                or overview.get("decision")!={"state":"approved","version":1,"outcome":row["outcome"],
                "conditions":[{"condition":row["condition"]}],
                "protected":{"coverage":"recorded","rows":[{"text":protection,"status":"fulfillment_unresolved"}]},
                "excluded":{"coverage":"none","rows":[]},"open_questions":{"coverage":"unknown","rows":[]}}):
            raise Failed("The cold Product overview did not preserve exact approved wording and scope.")
        versions=history.get("versions",[])
        if (latest["product"]!=saved["product"] or latest["draft"]!=saved["draft"] or
                latest["receipt"]==saved["receipt"] or latest["revision"]!=2 or latest["body"]!=expected_body or
                history.get("state")!="approval_history" or len(versions)!=1 or versions[0]["receipt"]!=visible):
            raise Failed("The proposal or receipt history did not survive cold owner restart.")
        if (metadata["conditions"]!=[{"condition":row["condition"]}] or
                metadata["outcome"]!=row["outcome"] or metadata["effective_from"]!=BASELINE_FROM or
                metadata["protections"]!={"state":"recorded","items":[protection]} or
                metadata["exclusions"]!={"state":"none","items":[]} or metadata["questions"]!={"state":"unknown","items":[]} or
                metadata["effective_end"]!={"state":"open"} or
                len(pin)!=1 or pin[0]["reference"]!=reference or pin[0]["digest"]!=sha256(raw).hexdigest() or
                pin[0]["start_line"] is not None or pin[0]["end_line"] is not None or
                data["basis"]["draft_revision"]!=saved["revision"] or data["basis"]["draft_receipt"]!=saved["receipt"]):
            raise Failed("Cold owner baseline or saved draft does not match the explicit approval.")
        request={**scope,"baseline_receipt":visible,"baseline_version":active["version"],
                 "citation":{key:pin[0][key] for key in ("reference","start_line","end_line")},"check_receipt":None}
        current_packet=send("preview_implementation_packet",request)
        if current_packet.get("state")!="implementation_packet" or send("review_pasted_proposal",{
                "selection":{"packet":request,"packet_digest":current_packet["packet_digest"]}
        }) != {"state":"unavailable"}:
            raise Failed("Cold owner allowed a proposal from the obsolete draft revision.")
        print("PRODUCTBRAIN_NATIVE_DRAFT_ADOPTION_PASS",flush=True)
        if codex_executable is not None:
            from smoke_linux_codex_same_approval import qualify_same_approval
            try:
                qualify_same_approval(codex_executable,owner=send,scope=scope,
                                      approval=active,reference=reference,visible_receipt=visible)
                # Same exact packaged owner after the fresh host exits.
                if (send("read_baseline",{**scope,"recorded_at":now,"effective_at":now})!=active or
                        send("read_baseline_history",scope)!=history or send("read_draft",None)["record"]!=latest):
                    raise Failed("The native host changed local approval, history, or draft.")
            except (KeyError,ValueError,RuntimeError,OSError,subprocess.SubprocessError):
                # The detailed app-server errors/payloads are internal to the disposable process.
                raise Failed("Same-profile native Codex approval proof could not be established.") from None
            print("PRODUCTBRAIN_ORDINARY_DIFF_HISTORY_CODEX_PASS",flush=True)
        if build_results:
            check_scope={**scope,"baseline_receipt":visible,"check_receipt":check_receipt}
            checks=send("read_build_checks",check_scope)
            if (checks.get("state")!="reviewed_checks" or checks.get("baseline_receipt")!=visible or
                    checks.get("check_receipt")!=check_receipt or checks.get("expected_comment") is not True or
                    checks.get("expected_seats")!=10):
                raise Failed("Cold packaged owner did not match the explicit UI check receipt and inputs.")
            if os.environ.get("PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE")=="1":
                from smoke_linux_codex_same_implementation_packet import qualify_same_implementation_packet
                from engine.python.workspace_ipc import LocalPeerError
                packet_query={**check_scope,"baseline_version":active["version"],
                              "citation":{key:pin[0][key] for key in ("reference","start_line","end_line")}}
                try:
                    send("preview_implementation_packet",packet_query,authenticated=False)
                except (LocalPeerError,ConnectionError):
                    pass
                else:
                    raise Failed("Unauthenticated owner IPC returned an implementation packet response.")
                try:
                    qualify_same_implementation_packet(codex_executable,
                        read_packet=lambda query:send("preview_implementation_packet",query),
                        scope=scope,approval=active,reference=reference,visible_receipt=visible,
                        check_receipt=check_receipt,checks=checks)
                    if (send("read_baseline",{**scope,"recorded_at":now,"effective_at":now})!=active or
                            send("read_baseline_history",scope)!=history or send("read_draft",None)["record"]!=latest or
                            send("read_build_checks",check_scope)!=checks):
                        raise Failed("The native packet reader changed ordinary local state.")
                except (AssertionError,KeyError,TypeError,ValueError,RuntimeError,OSError,subprocess.SubprocessError):
                    raise Failed("Same-profile native Codex packet proof could not be established.") from None
            empty=send("read_build_verification_history",check_scope)
            if empty.get("state")!="build_reports" or empty.get("runs")!=[]:
                raise Failed("Approving expected outcomes must not create observed build evidence.")
    if build_results:
        from engine.python.approval_owner import ApprovalOwner
        from engine.python.workspace_ipc import owner_identity
        from engine.python.workspace_lock import own_workspace
        from test_observed_guest_billing import run_disposable_canaries
        # The application and packaged owner have quit. Run only the fixed
        # independent real-write/readback canary harness in this private lab.
        # It takes the check receipt we already verified, never values from UI.
        try:
            with own_workspace(workspace) as fd:
                identity=owner_identity(fd)
                lab=ApprovalOwner(workspace,workspace_identity=identity.workspace,session=identity.incarnation)
                if lab("read_baseline",{**scope,"recorded_at":now,"effective_at":now})!=active:
                    raise Failed("The disposable observer was not bound to the installed approval.")
                # Exercise the fixed separately packaged synthetic product.
                # This adapter is test-only and not exposed to the app.
                reports=run_disposable_canaries(workspace,lab,scope,check_receipt,frozen_pilot=True,include_missing=True)
        except (OSError,ValueError,AssertionError,subprocess.SubprocessError):
            raise Failed("Independent actual canary observations could not be admitted.") from None
        def expected_reports(value):
            by_seats={}
            missing=[]
            if value.get("state")!="build_reports" or len(value.get("runs",[]))!=3:
                raise Failed("The recorded mismatch, match, or missing-proof build is absent.")
            for run in value["runs"]:
                checks={item["id"]:item for item in run["checks"]}
                comment,billing=checks["comment"],checks["billing"]
                if billing["status"]=="missing":
                    if (comment["status"]!="pass" or comment["observations"][0]["value"] is not True or
                            billing["expected"]!=10 or billing["observations"] or billing["more_observations"] or
                            run["all_pass"] is not False or not re.fullmatch(r"[0-9a-f]{32}",run["receipt"])):
                        raise Failed("The missing billing run fabricated proof or lost its real comment observation.")
                    missing.append(run)
                    continue
                seats=billing["observations"][0]["value"]
                if (comment["status"]!="pass" or comment["observations"][0]["value"] is not True or
                        billing["status"]!=("mismatch" if seats==11 else "pass") or
                        run["all_pass"]!=(seats==10) or not re.fullmatch(r"[0-9a-f]{32}",run["receipt"])):
                    raise Failed("Persisted evidence did not match the independent comment and billing observations.")
                by_seats[seats]=run
            if set(by_seats)!={10,11} or len(missing)!=1 or len({row["receipt"] for row in value["runs"]})!=3 or len({row["run"] for row in value["runs"]})!=3:
                raise Failed("Recorded builds did not preserve distinct actual results and receipts.")
            return by_seats,missing[0]
        by_seats,missing_billing=expected_reports(reports)
        # Real packaged, fresh owner reads identical scoped receipt history.
        with owner(workspace,runtime) as reopened:
            recovered=reopened("read_build_verification_history",check_scope)
            if (expected_reports(recovered)!=(by_seats,missing_billing) or reopened("read_build_checks",check_scope)!=checks or
                    reopened("read_baseline",{**scope,"recorded_at":now,"effective_at":now})!=active or
                    reopened("read_draft",None)["record"]!=latest):
                raise Failed("Cold packaged owner changed the baseline, check, observed receipt, or draft.")
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            open_review()
            ui.activate(process,window,keyboard,"Review build expectations")
            ui.wait(process,lambda:ui.button(window,"Show check receipt",enabled=True),
                    "Saved check did not reopen in the ordinary application.")
            ui.activate(process,window,keyboard,"Show check receipt")
            if ui.wait(process,receipt_text,"Reopened application did not expose the saved check receipt.")!=check_receipt:
                raise Failed("The reopened check receipt differs from the exact approved receipt.")
            ui.activate(process,window,keyboard,"Open observed build results")
            ui.wait(process,lambda:text_node("Observed builds",{"heading"}),"Observed builds did not open.")
            require_text("Results describe the recorded build and environment, not the current deployment.")
            require_text("One recorded run has a mismatch.")
            private_capture(capture_dir,keyboard,"05-observed-builds")
            ordered=sorted(reports["runs"],key=lambda run:(
                -int(any(check["status"]=="mismatch" for check in run["checks"])),-run["recorded_at"]))
            seats_by_receipt={row["receipt"]:seats for seats,row in by_seats.items()}
            for i,run in enumerate(ordered,1):
                seats=seats_by_receipt.get(run["receipt"])
                title,status=(("Mismatch","Mismatch") if seats==11 else ("All checks matched","Matched")
                              if seats==10 else ("Unverified","Unverified"))
                heading=ui.wait(process,lambda:text_node(title,{"heading"}),"Expected measured build summary is missing.")
                block=heading.parent
                def row_label(expected):
                    def contents(node):
                        try:
                            return " ".join(ui.value(node).split())
                        except Unsupported:
                            return ""
                    for node in ui.nodes(block):
                        if not ui.has(node,api.STATE_VISIBLE):
                            continue
                        if ui.label(node)==expected or contents(node)==expected:
                            return True
                        # A WebKit description term/value can preserve markup
                        # as separate accessible text leaves. Accept only one
                        # exact joined definition in this named run, not words
                        # appearing independently in another run or overflow.
                        if node.getRoleName() in {"description value","definition"}:
                            leaves=(ui.label(child) or contents(child) for child in ui.nodes(node)
                                    if child!=node and child.getChildCount()==0 and ui.has(child,api.STATE_VISIBLE))
                            if " ".join(" ".join(leaves).split())==expected:
                                return True
                    return None
                observed=seats if seats is not None else "No qualifying observation"
                for statement in ("Matched · Expected Persisted · Observed Persisted",
                                  f"{status} · Expected 10 · Observed {observed}"):
                    ui.wait(process,lambda:row_label(statement),"A measured run is missing its exact independent readbacks.")
                ui.activate(process,window,keyboard,f"Show build details for run {i}")
                receipt=run["receipt"]
                ui.wait(process,lambda:row_label(receipt),"The visible measured build receipt does not match the cold owner.")
                for check in run["checks"]:
                    for observation in check["observations"]:
                        observed=datetime.fromtimestamp(observation["observed_at"]/1000,timezone.utc)
                        stamp=observed.isoformat(timespec="milliseconds").replace("+00:00","Z")
                        value=observation["value"]
                        label=("Persisted" if value else "Did not persist") if type(value) is bool else str(value)
                        statement=f"Observed {label} · {stamp} · Source {observation['source']}"
                        ui.wait(process,lambda:row_label(statement),
                                "An observed value, UTC time, and exact source were not presented together.")
                require_text("Not reported")
                if seats is None:
                    ui.wait(process,lambda:row_label("No qualifying proof"),
                            "The missing billing run displayed a proof source.")
                ui.activate(process,window,keyboard,f"Hide build details for run {i}")
            print("PRODUCTBRAIN_ORDINARY_MISSING_BILLING_PROOF_PASS",flush=True)
            inquiry="Investigate mismatch in run 1"
            ui.activate(process,window,keyboard,inquiry)
            ui.wait(process,lambda:text_node("Investigate build mismatch",{"heading"}),
                    "Mismatch investigation did not open.")
            require_text("Expected 10 · Observed 11")
            require_text("The cause is unknown. A replacement result won’t change this original record.")
            ui.activate(process,window,keyboard,"Preview repair brief for Paid seats")
            brief=ui.wait(process,lambda:text_node("Local repair brief · not sent",{"heading"}),
                    "Exact local repair brief did not open.")
            block=brief.parent
            original_mismatch=by_seats[11]
            check=next(row for row in original_mismatch["checks"] if row["id"]=="billing")
            for observation in check["observations"]:
                utc=datetime.fromtimestamp(observation["observed_at"]/1000,timezone.utc)
                stamp=utc.isoformat(timespec="milliseconds").replace("+00:00","Z")
                statement=f"11 · {stamp} · Source {observation['source']}"
                ui.wait(process,lambda:row_label(statement),"Repair brief did not preserve exact prior proof.")
            ui.wait(process,lambda:row_label("Guest comment · Expected Persisted · Matched"),
                    "Repair brief lost the other reviewed invariant.")
            for exact in (original_mismatch["receipt"],check_receipt):
                ui.wait(process,lambda:row_label(exact),"Repair brief did not expose the exact original receipt.")
            require_text("Confirm both invariants independently on an explicitly reviewed new build. No replacement, investigation resolution or build chronology is established here.")
            ui.activate(process,window,keyboard,"Hide repair brief for Paid seats")
            print("PRODUCTBRAIN_ORDINARY_BUILD_REPAIR_BRIEF_PASS",flush=True)
            compare_button="Compare selected build"
            if ui.button(window,compare_button,enabled=True) is not None:
                raise Failed("Mismatch comparison selected another build without an explicit choice.")
            select_item("Compare another recorded build",1)
            ui.activate(process,window,keyboard,compare_button)
            ui.wait(process,lambda:text_node("Selected comparison · not a confirmed replacement",{"heading"}),
                    "The selected independent build comparison did not open.")
            for seats in (11,10):
                check=next(row for row in by_seats[seats]["checks"] if row["id"]=="billing")
                for observation in check["observations"]:
                    utc=datetime.fromtimestamp(observation["observed_at"]/1000,timezone.utc)
                    stamp=utc.isoformat(timespec="milliseconds").replace("+00:00","Z")
                    require_text(f"Observed {seats} · {stamp} · Source {observation['source']}")
            require_text("This comparison does not resolve the investigation or change either build record.")
            keyboard.key("Escape")
            def mismatch_opener():
                node=ui.button(window,inquiry,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):
                        return node
                return None
            ui.wait(process,mismatch_opener,"Mismatch investigation did not restore the original run control.")
            print("PRODUCTBRAIN_ORDINARY_BUILD_PAIR_COMPARISON_PASS",flush=True)
            print("PRODUCTBRAIN_ORDINARY_BUILD_MISMATCH_REVIEW_PASS",flush=True)
            ui.activate(process,window,keyboard,"Close observed builds")
            ui.activate(process,window,keyboard,"Close build expectations")
            ui.activate(process,window,keyboard,"Compare with approved baseline")
            ui.wait(process,lambda:text_node("Product Diff",{"heading"}),"Product Diff did not reopen")
            check_packet(expected_check=check_receipt)
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:
                raise Failed("Normal Quit after cold observed reports returned an error.")
        # These incumbent markers belong to the original completed build
        # review and clean Quit, not the added local finding workflow.
        print("PRODUCTBRAIN_ORDINARY_FROZEN_PILOT_PROOF_PASS",flush=True)
        print("PRODUCTBRAIN_ORDINARY_BUILD_RECEIPTS_PASS",flush=True)
        from engine.python.build_investigation_owner import FILE as finding_file
        finding_path=workspace/finding_file
        finding_fence={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3") if p.name!=finding_file}
        # Fresh ordinary GUI, same exact saved product/checks/observed builds.
        # No incumbent pass is contingent on this additional new operation.
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            open_review()
            ui.activate(process,window,keyboard,"Review build expectations")
            ui.activate(process,window,keyboard,"Open observed build results")
            ui.activate(process,window,keyboard,"Investigate mismatch in run 1")
            select_item("Compare another recorded build",1)
            ui.activate(process,window,keyboard,"Compare selected build")
            ui.wait(process,lambda:text_node("Selected comparison · not a confirmed replacement",{"heading"}),
                    "The local finding's exact selected comparison did not reopen.")
            # Ordinary explicit preparation persists this exact local job;
            # no result is produced until a separate authorized run request.
            def finding_status_or_diagnostic(expected,control,phase):
                try:
                    ui.wait(process,lambda:ui.finding_status(window,expected) if ui.finding_control(window,control) else None,
                            "Exact local finding status/control missing: "+phase)
                except Failed:
                    # Only bounded fixed booleans, not user text, paths, IDs,
                    # receipts, environment, credentials or raw SQL rows.
                    ready=bool(ui.finding_control(window,"Run or resume finding"))
                    retry=bool(ui.finding_control(window,"Retry finding lookup"))
                    pending=bool(ui.finding_status(window,"Prepared locally. It will stay here until run or cancelled."))
                    unavailable=bool(ui.finding_status(window,"The exact recorded comparison is unavailable. No substitute was used."))
                    file_present=journal_pending=journal_done=False
                    try:
                        import stat
                        info=finding_path.lstat()
                        file_present=(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid()
                                      and stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1)
                        if file_present:
                            with closing(sqlite3.connect(finding_path.as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
                                rows=db.execute("SELECT state,fence FROM jobs LIMIT 2").fetchall()
                                count=db.execute("SELECT count(*) FROM results").fetchone()
                                journal_pending=rows==[("pending",0)] and count==(0,)
                                journal_done=rows==[("done",1)] and count==(1,)
                    except (OSError,sqlite3.Error):pass
                    print(f"Native local finding diagnostic {phase}: region={bool(ui.finding_region(window))} "
                          f"run={ready} retry={retry} pending={pending} unavailable={unavailable} "
                          f"private_file={file_present} journal_pending={journal_pending} journal_done={journal_done}",flush=True)
                    raise
            ui.activate(process,window,keyboard,"Prepare local finding")
            finding_status_or_diagnostic("Prepared locally. It will stay here until run or cancelled.",
                                         "Run or resume finding","prepare")
            finding_request={**check_scope,"original":{k:by_seats[11][k] for k in ("run","receipt")},
                             "selected":{k:by_seats[10][k] for k in ("run","receipt")},"assertion":"billing"}
            with closing(sqlite3.connect(finding_path.as_uri()+"?mode=ro",uri=True)) as db:
                if db.execute("SELECT state,fence FROM jobs").fetchall()!=[("pending",0)] or db.execute("SELECT count(*) FROM results").fetchone()!=(0,):
                    raise Failed("Local finding preparation must retain exactly one unstarted job.")
            keyboard.key("Escape")
            ui.wait(process,mismatch_opener,"Prepared finding did not restore the exact original run control.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Normal Quit after prepared local finding failed.")
        # The actual packaged desktop owner now receives one exact run
        # request through authenticated framed IPC. The disposable harness
        # observes the exact live owner's open journal descriptor while a
        # short no-mutation SQLite reservation excludes committing the effect,
        # disconnects during this execution, then releases the reservation.
        # No network/provider involved.
        with owner(workspace,runtime) as disconnected:
            if disconnected("read_build_investigation",finding_request).get("state")!="pending":
                raise Failed("Cold owner did not recover the prepared finding.")
            disconnected("run_build_investigation",finding_request,disconnect_during_job_open=True)
            deadline=time.monotonic()+10
            found=None
            while time.monotonic()<deadline:
                with closing(sqlite3.connect(finding_path.as_uri()+"?mode=ro",uri=True)) as db:
                    found=db.execute("SELECT receipt FROM results").fetchall()
                    states=db.execute("SELECT state,fence FROM jobs").fetchall()
                if len(found)==1 and states==[("done",1)]:break
                time.sleep(.05)
            else:raise Failed("Disconnected local finding did not commit exactly once.")
        with owner(workspace,runtime) as cold_finding:
            finding=cold_finding("read_build_investigation",finding_request)
            if (finding.get("state")!="finding" or finding.get("receipt")!=found[0][0] or
                    finding["result"]["original"]!=by_seats[11] or finding["result"]["selected"]!=by_seats[10] or
                    finding["result"]["cause"]!="unknown" or finding["result"]["policy_changed"] is not False or
                    finding["result"]["baseline"]["receipt"]!=visible or
                    finding["result"]["baseline"]["pins"][0]["reference"]!=reference or
                    any(cold_finding("run_build_investigation",finding_request)!=finding for _ in range(2))):
                raise Failed("Cold local finding replay changed the immutable original or receipt.")
        if finding_fence!={p.name:p.read_bytes() for p in workspace.glob("*.sqlite3") if p.name!=finding_file}:
            raise Failed("Local finding changed an existing evidence, approval or report journal.")
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            open_review()
            ui.activate(process,window,keyboard,"Review build expectations")
            ui.activate(process,window,keyboard,"Open observed build results")
            ui.activate(process,window,keyboard,"Investigate mismatch in run 1")
            select_item("Compare another recorded build",1)
            ui.activate(process,window,keyboard,"Compare selected build")
            finding_status_or_diagnostic(
                "Finding saved. The selected build matched the reviewed paid-seat check. The cause, current deployment and replacement remain unknown.",
                "Reopen saved finding","cold-result")
            require_surface_text("Saved local investigation","Guest comment: Matched","local finding independent comment guard")
            require_surface_text("Saved local investigation",finding["receipt"],"local finding receipt")
            ui.activate(process,window,keyboard,"Reopen saved finding")
            finding_status_or_diagnostic(
                "Finding saved. The selected build matched the reviewed paid-seat check. The cause, current deployment and replacement remain unknown.",
                "Reopen saved finding","replayed-result")
            require_surface_text("Saved local investigation",finding["receipt"],"replayed local finding receipt")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Normal Quit after local finding returned an error.")
        print("PRODUCTBRAIN_ORDINARY_LOCAL_BUILD_FINDING_PASS",flush=True)
    finish_baseline_phase("cold-approval-and-build")
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Product")
        ui.wait(process,lambda:text_node("Approved decision",{"heading"}),
                "Product Overview did not expose the approved decision.")
        require_text(row["outcome"])
        require_text(protection)
        if investigation_text(replacement):
            raise Failed("The Product Overview displayed later draft wording as approved.")
        def explorer_heading_focused():
            root=doc()
            if root is None or ui.button(window,"Return to workspace",enabled=True) is None:
                return None
            for node in ui.nodes(root):
                if node.getRoleName()!="heading" or ui.label(node)!="Product overview":
                    continue
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):
                    return node
            return None
        def browse_launcher_focused():
            node=ui.button(window,"Browse product items",enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):
                    return node
            return None
        for visit in (1,2):
            ui.activate(process,window,keyboard,"Browse product items")
            ui.wait(process,explorer_heading_focused,
                    f"Product Explorer visit {visit} did not focus its heading.")
            ui.activate(process,window,keyboard,"Return to workspace")
            try:
                ui.wait(process,browse_launcher_focused,
                        f"Return from Product Explorer visit {visit} did not restore its launcher focus.")
            except Failed:
                # A logical DOM focus can still fail accessible SHOWING when
                # an async Overview refresh moves the launcher out of view.
                # Report only bounded role/state tuples and known labels in
                # this same qualified app; no content, IDs or field values.
                try:
                    keyboard.check()
                    root=doc()
                    allowed={"Browse product items","Return to workspace",
                             "Product overview","Sources kept for this product"}
                    focused=[];launchers=[]
                    for candidate in ui.nodes(root) if root is not None else ():
                        try:
                            candidate.clearCache()
                            name=ui.label(candidate)
                            role=candidate.getRoleName()
                            role=role if role in {"push button","heading","toggle button",
                                "document web","document frame","panel","section","entry",
                                "text","link","other","combo box","frame"} else "other"
                            states=tuple(ui.has(candidate,state) for state in (
                                api.STATE_FOCUSED,api.STATE_VISIBLE,api.STATE_SHOWING,
                                api.STATE_FOCUSABLE,api.STATE_SENSITIVE))
                            detail=(name if name in allowed else "<other>",role,states)
                            if name=="Browse product items" and len(launchers)<8:
                                launchers.append(detail)
                            if states[0] and len(focused)<8:
                                focused.append(detail)
                            if len(launchers)>=8 and len(focused)>=8: break
                        except (LookupError,RuntimeError,bus_error):
                            continue
                    print("Product Explorer return diagnostic (focused,visible,showing,focusable,sensitive): "
                          f"launcher={launchers!r}, focused={focused!r}",flush=True)
                except (Failed,Unsupported,LookupError,RuntimeError,bus_error):
                    print("Product Explorer return diagnostic unavailable.",flush=True)
                raise
        print("PRODUCTBRAIN_ORDINARY_PRODUCT_BROWSE_FOCUS_PASS",flush=True)
        # Same installed ordinary workspace: the real current saved case is
        # reachable through Browse, not a synthetic catalogue or an empty
        # viewport. The proposal changed at revision two; only the original
        # approved baseline may be displayed as intent.
        browse_before={name:(workspace/name).read_bytes() for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3")}
        ui.activate(process,window,keyboard,"Browse product items")
        ui.wait(process,explorer_heading_focused,"Saved-case Browse heading did not focus.")
        search_label="Search saved cases"
        ui.owner_field_edit(process,window,keyboard,search_label,row["name"],
            authorized_values={search_label:row["name"]})
        ui.activate(process,window,keyboard,"Apply filters")
        record_label=row["name"]+" · Saved case"
        ui.wait(process,lambda:ui.button(window,record_label,enabled=True),
            "Exact current saved-case search result is missing.")
        ui.activate(process,window,keyboard,record_label)
        ui.wait(process,lambda:text_node("Approved baseline",{"heading"}),
            "Installed Browse did not show the distinct approved baseline.")
        ui.wait(process,lambda:text_node("Saved draft · not an approval",{"heading"}),
            "Installed Browse did not distinguish saved draft from approved intent.")
        for label,value in (("saved draft outcome",replacement),("approved outcome",row["outcome"]),
                            ("recorded protection",protection),("distinct saved and approved wording","The saved outcome differs from the approved baseline.")):
            require_surface_text(row["name"],value,"saved-case Browse "+label)
        citation_label="Read source: Owner review.txt"
        ui.activate(process,window,keyboard,citation_label)
        ui.wait(process,lambda:text_node("Owner review.txt",{"heading"}),
            "Installed Browse did not open the exact approved source.")
        def browse_quote():
            root=doc()
            if root is None:return None
            return next((node for node in ui.nodes(root) if ui.label(node)=="Exact approved source text"
                         and ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None)
        quote=ui.tab_to(process,window,keyboard,browse_quote,"Exact approved source text",required=True)
        def browse_quote_words(node):
            try:return " ".join(ui.value(node).split())
            except Unsupported:return ui.label(node)
        expected_quote=" ".join(raw.decode("ascii").split())
        def exact_browse_quote():
            current=browse_quote()
            if current is None or current!=quote:return None
            current.clearCache()
            if not (ui.has(current,api.STATE_FOCUSED) and ui.has(current,api.STATE_SHOWING)):return None
            leaves=(browse_quote_words(node) for node in ui.nodes(current) if node!=current and
                    node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
            if expected_quote in (browse_quote_words(current)," ".join(" ".join(leaves).split())):return current
            return None
        ui.wait(process,exact_browse_quote,"Installed Browse exact approved citation or focus unavailable.")
        def exact_browse_focus(label):
            node=ui.button(window,label,enabled=True)
            if node is None:return None
            node.clearCache()
            return node if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING) else None
        ui.activate(process,window,keyboard,"Back to product record")
        ui.wait(process,lambda:exact_browse_focus(citation_label),
            "Back from exact citation did not focus the same source opener.")
        ui.activate(process,window,keyboard,"Back to results")
        ui.wait(process,lambda:exact_browse_focus(record_label),
            "Back from case detail did not focus the same saved-case search result.")
        field=ui.owner_named_field(window,search_label)
        if field is None or ui.value(field)!=row["name"]:
            raise Failed("Returned saved-case search text changed.")
        ui.activate(process,window,keyboard,"Return to workspace")
        ui.wait(process,browse_launcher_focused,"Saved-case Browse did not return to its launcher.")
        if {name:(workspace/name).read_bytes() for name in browse_before}!=browse_before:
            raise Failed("Installed saved-case Browse changed protected workspace stores.")
        print("PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_PASS",flush=True)
        ui.tab_to(process,window,keyboard,lambda:ui.search_launcher(window),"Search",required=True)
        keyboard.key("Return")
        ui.activate(process,window,keyboard,"Use standard search form")
        term="Discovery exercise.txt"
        ui.fill(process,window,keyboard,"Search by name or ID",term,authorized_values={"Search by name or ID":term})
        keyboard.key("Return")
        ui.activate(process,window,keyboard,term+" · Kept from discovery")
        ui.activate(process,window,keyboard,"Open exact source")
        ui.wait(process,lambda:text_node(term,{"heading"}),
                "Search did not open the exact kept evidence.")
        def retained_quote():
            root=doc()
            if root is None:
                return None
            return next((node for node in ui.nodes(root) if ui.label(node)=="Cited source text" and
                         ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None)
        quote=ui.tab_to(process,window,keyboard,retained_quote,"Cited source text",required=True)
        def quote_words(node):
            try:
                return " ".join(ui.value(node).split())
            except Unsupported:
                return ui.label(node)
        expected=" ".join(retained_raw.decode("ascii").split())
        leaves=(quote_words(node) for node in ui.nodes(quote) if node!=quote and
                node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
        if quote_words(quote)!=expected and " ".join(" ".join(leaves).split())!=expected:
            raise Failed("Search opened text other than the exact retained source.")
        # Selecting the same result again leaves the route unchanged, so
        # closing Search must restore its launcher rather than body focus.
        ui.tab_to(process,window,keyboard,lambda:ui.search_launcher(window),"Search",required=True)
        keyboard.key("Return")
        ui.activate(process,window,keyboard,term+" · Kept from discovery")
        ui.activate(process,window,keyboard,"Open exact source")
        def returned_search():
            node=ui.search_launcher(window)
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,returned_search,"Reopening the same exact route lost Search launcher focus.")
        ui.tab_to(process,window,keyboard,retained_quote,"Cited source text",required=True)
        keyboard.key("Escape")
        ui.wait(process,lambda:text_node("Approved decision",{"heading"}),
                "Closing the exact evidence search result did not return to Product.")
        print("PRODUCTBRAIN_ORDINARY_KEPT_EVIDENCE_SEARCH_PASS",flush=True)
        # Exact same kept source, reached from the disclosure on Product
        # rather than the Search result or Evidence destination.
        disclosure_label="Sources kept for this product"
        def kept_product_disclosure():
            root=doc()
            return next((node for node in ui.nodes(root) if ui.label(node)==disclosure_label and
                         ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None) if root else None
        ui.tab_to(process,window,keyboard,kept_product_disclosure,disclosure_label,required=True)
        keyboard.key("Return")
        require_text("Kept as evidence, not approved product knowledge.")
        ui.activate(process,window,keyboard,term)
        ui.wait(process,lambda:text_node(term,{"heading"}),
                "Product disclosure did not open the kept source.")
        reopened_quote=ui.tab_to(process,window,keyboard,retained_quote,"Cited source text",required=True)
        reopened_leaves=(quote_words(node) for node in ui.nodes(reopened_quote) if node!=reopened_quote and
                        node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
        if quote_words(reopened_quote)!=expected and " ".join(" ".join(reopened_leaves).split())!=expected:
            raise Failed("Product opened text other than the exact retained source.")
        keyboard.key("Escape")
        def returned_product_source():
            node=ui.button(window,term,enabled=True)
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,returned_product_source,"Rechecked Product source did not restore its exact launcher focus.")
        require_text("Kept as evidence, not approved product knowledge.")
        print("PRODUCTBRAIN_ORDINARY_PRODUCT_KEPT_CONTEXT_PASS",flush=True)
        ui.activate(process,window,keyboard,"Evidence")
        label="Discovery exercise.txt"
        ui.activate(process,window,keyboard,label)
        ui.wait(process,lambda:text_node(label,{"heading"}),"Kept source did not reopen from Evidence.")
        keyboard.key("Escape")
        def retained_opener():
            item=ui.button(window,label,enabled=True)
            if item is not None:
                item.clearCache()
                if ui.has(item,api.STATE_FOCUSED):
                    return item
            return None
        ui.wait(process,retained_opener,"The retained source reader did not restore keyboard focus.")
        ui.activate(process,window,keyboard,"Product")
        ui.wait(process,lambda:text_node("Approved decision",{"heading"}),
                "Product did not reopen before the retained-evidence re-entry.")
        ui.activate(process,window,keyboard,"Evidence")
        ui.activate(process,window,keyboard,label)
        def focused_retained_heading():
            node=text_node(label,{"heading"})
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,focused_retained_heading,"Re-entered retained source did not focus its exact reader.")
        def retained_reader():
            root=doc()
            if root is None: return None
            hits=[n for n in ui.nodes(root) if ui.label(n)=="Evidence inspector" and ui.has(n,api.STATE_VISIBLE)]
            return hits[0] if len(hits)==1 else None
        ui.reveal_citation(process,window,keyboard,retained_reader,"Exact citation","Exact reentered retained citation")
        require_text(retained["reference"])
        keyboard.key("Escape")
        ui.wait(process,retained_opener,"Re-entered retained source did not restore its keyboard launcher.")
        print("PRODUCTBRAIN_ORDINARY_RETAINED_SOURCE_REENTRY_PASS",flush=True)

        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Normal Quit after Product Overview and Evidence returned an error.")
    print("PRODUCTBRAIN_ORDINARY_RETAINED_DISCOVERY_UI_PASS",flush=True)
    finish_baseline_phase("retained-discovery-and-overview")
    # The packaged owner adds a synthetic correction between desktop runs.
    # On restart the old approval remains visible only as history, never as
    # a current comparison or implementation packet.
    corrected=b"Correction: guest invitations require another review.\r\n"
    with owner(workspace,runtime) as send:
        addition=send("add_evidence",{"caption":"Owner review.txt","bytes":b64encode(corrected).decode("ascii"),
                                     "replaces":reference})
        if addition.get("state")!="added" or addition.get("reference") in (None,reference):
            raise Failed("The packaged owner did not add an exact correction.")
    with owner(workspace,runtime) as send:
        diff_scope={key:latest[key] for key in ("product","draft","revision","receipt")}
        diff_scope["case_id"]=scope["case_id"]
        if send("read_local_product_diff",diff_scope)!={
                "state":"baseline_needs_review",**scope,"draft_revision":latest["revision"]}:
            raise Failed("The cold owner did not report the exact baseline review state for Product Diff.")
        from engine.python.workspace_ipc import LocalPeerError
        try:
            send("preview_diff_source_correction",diff_scope,authenticated=False)
        except (LocalPeerError,ConnectionError):
            pass
        else:
            raise Failed("Unauthenticated owner IPC returned a correction preview response.")
        expected_correction={
            "state":"baseline_needs_review",**scope,"draft_revision":latest["revision"],
            "source_correction":{"previous_receipt":active["receipt"],"draft":latest["draft"],
                "draft_receipt":latest["receipt"],
                "original":{"reference":reference,"start_line":None,"end_line":None,"text":raw.decode("utf-8")},
                "replacement":{"reference":addition["reference"],"text":corrected.decode("utf-8")}}}
        if send("preview_diff_source_correction",diff_scope)!=expected_correction:
            raise Failed("The owner preview did not contain the exact approved citation and linked correction.")
        try:send("read_correction_route",diff_scope,authenticated=False)
        except (LocalPeerError,ConnectionError):pass
        else:raise Failed("Unauthenticated caller received an owner correction route.")
        routed=send("read_correction_route",diff_scope)
        if (routed.get("state")!="correction_route" or routed.get("scope")!=diff_scope
                or routed.get("previous_receipt")!=active["receipt"] or routed.get("approved_recorded_at")!=active["recorded_at"]
                or routed.get("original")!=expected_correction["source_correction"]["original"]
                or routed.get("replacement")!=expected_correction["source_correction"]["replacement"]
                or routed.get("materiality")!="unknown" or routed.get("source_revision_dates")!="not_recorded"):
            raise Failed("Corrected owner route did not preserve both exact sources and the historical approval clock.")
        if send("read_correction_route",{**diff_scope,"product":"0"*32})!={"state":"unavailable"}:
            raise Failed("Owner correction route crossed the product scope.")
        for key in ("case_id","receipt"):
            if send("preview_diff_source_correction",{**diff_scope,key:"0"*32})!={"state":"unavailable"}:
                raise Failed(f"The owner exposed a correction for the wrong {key}.")
        if send("read_overview",overview_query).get("decision")!={"state":"needs_review"}:
            raise Failed("The cold Product overview showed stale approved wording after correction.")
        attention=send("read_attention",None)
        if (attention!=send("read_attention",None) or attention.get("current_decision")!="review_needed"
                or attention.get("current_reason")!="linked_source_correction"
                or attention.get("view",{}).get("quiet") is not False
                or attention.get("view",{}).get("coverage")!="not_checked"):
            raise Failed("The cold owner did not preserve one scoped attention prompt with unknown scan coverage.")
        if (send("read_baseline",{**scope,"recorded_at":now,"effective_at":now})!={"state":"needs_review"} or
                send("preview_implementation_packet",request)!={"state":"unavailable"} or
                send("read_baseline_history",scope)!=history or send("read_draft",None)["record"]!=latest):
            raise Failed("A correction did not block the old packet or altered approval history or draft.")
    reference=addition["reference"]
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_review()
        ui.activate(process,window,keyboard,"Compare with approved baseline")
        ui.wait(process,lambda:text_node("Product Diff",{"heading"}),"Product Diff did not open after correction.")
        status="The previous approval can’t be verified against current evidence. Review the latest source before preparing a new baseline."
        ui.wait(process,lambda:ui.has_status(window,status),"Installed Product Diff omitted the review-needed status.")
        if ui.button(window,"Preview approved implementation packet") is not None or ui.button(window,"Compare exact saved revisions") is not None:
            raise Failed("A corrected source left an obsolete packet or raw accepted baseline accessible.")
        question="Does this source correction change the decision?"
        def correction_disclosure():
            return next((node for node in ui.nodes(doc()) if ui.label(node)==question
                        and ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None) if doc() else None
        ui.tab_to(process,window,keyboard,correction_disclosure,question,required=True)
        if text_node("Linked replacement",{"heading"}) is not None:
            raise Failed("The exact correction was exposed before its disclosure was opened.")
        keyboard.key("Return")
        ui.wait(process,lambda:text_node("Original citation",{"heading"}),
                "Product Diff did not disclose the exact original citation.")
        ui.wait(process,lambda:text_node("Linked replacement",{"heading"}),
                "Product Diff did not disclose the linked replacement.")
        def check_correction_text(label, raw_bytes):
            def locate():
                root=doc()
                return next((node for node in ui.nodes(root) if ui.label(node)==label
                             and ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None) if root else None
            quote=ui.tab_to(process,window,keyboard,locate,label,required=True)
            expected=" ".join(raw_bytes.decode("utf-8").split())
            leaves=(quote_words(node) for node in ui.nodes(quote) if node!=quote and
                    node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
            if quote_words(quote)!=expected and " ".join(" ".join(leaves).split())!=expected:
                raise Failed(f"Product Diff displayed unexpected wording in {label}.")
        check_correction_text("Original cited text",raw)
        check_correction_text("Linked replacement text",corrected)
        require_text("Whether the correction changes the decision is unknown. A citation link is not proof of impact.")
        require_text("No conclusion about unlisted customer groups.")
        if routed.get("current_draft_case") and (routed.get("deferral") or {}).get("deferred") is False:
            snapshot_paths=tuple(workspace/name for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"))
            before_review=tuple(p.read_bytes() for p in snapshot_paths)
            ui.activate(process,window,keyboard,"Defer linked correction")
            ui.wait(process,lambda:ui.button(window,"Confirm deferral in comparison",enabled=True),
                    "Exact correction did not require confirmation before deferring.")
            ui.activate(process,window,keyboard,"Cancel deferral")
            if tuple(p.read_bytes() for p in snapshot_paths)!=before_review:
                raise Failed("Canceling the correction confirmation changed saved draft, evidence or approval.")
        print("PRODUCTBRAIN_ORDINARY_CORRECTION_ROUTE_PASS",flush=True)
        print("PRODUCTBRAIN_ORDINARY_DIFF_CORRECTION_PREVIEW_PASS",flush=True)
        ui.activate(process,window,keyboard,"Close Product Diff")
        check_history(read_decision=True)
        ui.activate(process,window,keyboard,"Product")
        ui.wait(process,lambda:ui.has_status(window,"The selected case’s approved decision needs review."),
                "Product Overview did not disclose the corrected decision state.")
        if text_node("Approved decision",{"heading"}) is not None:
            raise Failed("Product Overview still displayed the outdated decision.")
        ui.activate(process,window,keyboard,"Home")
        ui.wait(process,lambda:text_node("An approved decision needs review",{"heading"}),
                "Home did not flag the current decision requiring review.")
        ui.wait(process,lambda:ui.has_status(window,"A cited source has a linked correction. Review whether it changes this decision."),"Home omitted the verified correction reason.")
        ui.wait(process,lambda:ui.button(window,"Defer this correction",enabled=True),"Exact correction deferral was unavailable.")
        ui.activate(process,window,keyboard,"Defer this correction")
        ui.activate(process,window,keyboard,"Confirm correction deferral")
        ui.wait(process,lambda:ui.has_status(window,"This exact correction is deferred until it changes. The approved decision still needs review."),
                "Owner-confirmed correction deferral was not read back.")
        ui.activate(process,window,keyboard,"Product")
        ui.activate(process,window,keyboard,"Home")
        ui.wait(process,lambda:ui.has_status(window,"This exact correction is deferred until it changes. The approved decision still needs review."),
                "Deferring one exact correction lost the generic review or did not survive navigation.")
        print("PRODUCTBRAIN_ORDINARY_CORRECTION_DEFERRAL_PASS",flush=True)
        ui.activate(process,window,keyboard,"Review in Product")
        ui.wait(process,lambda:ui.has_status(window,"The selected case’s approved decision needs review."),
                "The Home review action did not return to the scoped Product decision.")
        print("PRODUCTBRAIN_ORDINARY_ATTENTION_DECISION_PASS",flush=True)
        ui.activate(process,window,keyboard,"Home")
        ui.activate(process,window,keyboard,"Open decision draft")
        # Navigation preserves the mounted saved-case review. Explicitly
        # return to the working copy before locating its editable condition.
        ui.wait(process,lambda:text_node("Review saved case",{"heading"}),
                "Returning from Home did not restore the saved-case review.")
        ui.tab_to(process,window,keyboard,
                  lambda:ui.button(window,"Return to draft",enabled=True),
                  "Return to draft",required=True)
        keyboard.key("Return")
        condition=ui.tab_to(process,window,keyboard,lambda:ui.field(window,"When"),"When",required=True)
        keyboard.key("ctrl+a")
        keyboard.key("BackSpace")
        temporary="Keep this unsaved edit while checking the source."
        ui.fill(process,window,keyboard,"When",temporary,authorized_values={"When":temporary})
        ui.activate(process,window,keyboard,"Inspect evidence")
        ui.activate(process,window,keyboard,"Open a citation or attach a file")
        ui.wait(process,lambda:text_node("Read the original evidence",{"heading"}),
                "Manual evidence reader did not open.")
        def citation_control():
            node=ui.field(window,"Citation")
            return node if node is not None and all(ui.has(node,state) for state in
                    (api.STATE_SHOWING,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)) else None
        try:
            ui.fill(process,window,keyboard,"Citation",reference,
                    authorized_values={"Citation":reference},locate=citation_control,required=True)
        except Failed:
            root=doc()
            roles={"entry","text","spin button","input"}
            counts={role:0 for role in sorted(roles)}
            exact=[]
            for node in ui.nodes(root) if root is not None else ():
                role=node.getRoleName()
                if role in roles:
                    counts[role]+=1
                if ui.label(node)=="Citation" and len(exact)<8:
                    exact.append((role if role in roles|{"label","static","paragraph"} else "other",
                                  *(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))))
            print(f"Native Citation diagnostics (role, visible, focusable, sensitive): {exact}; role counts: {counts}",flush=True)
            raise
        ui.activate(process,window,keyboard,"Open citation")
        selected_text=" ".join(corrected.decode("ascii").split())
        def corrected_passage():
            heading=text_node("Owner review.txt",{"heading"})
            if heading is None or heading.parent is None:
                return None
            for node in ui.nodes(heading.parent):
                if node==heading or not all(ui.has(node,state) for state in
                                            (api.STATE_SHOWING,api.STATE_FOCUSABLE)):
                    continue
                words=quote_words(node)
                leaves=(quote_words(leaf) for leaf in ui.nodes(node) if leaf!=node and
                        leaf.getChildCount()==0 and ui.has(leaf,api.STATE_VISIBLE))
                if words==selected_text or " ".join(" ".join(leaves).split())==selected_text:
                    return node
            return None
        ui.wait(process,corrected_passage,"The selected reader did not expose the corrected passage.")
        ui.activate(process,window,keyboard,"Compare with previous revision")
        ui.wait(process,lambda:text_node("Compare revisions",{"heading"}),"The same-name revisions did not compare.")
        ui.wait(process,lambda:text_node("Earlier wording",{"heading"}),"Earlier passage column missing.")
        ui.wait(process,lambda:text_node("Revised wording",{"heading"}),"Revised passage column missing.")
        # The split reader can keep the evidence list and its disclosures
        # showing. Compare only the individually named version disclosures.
        for title,label,target in (
                ("Earlier wording","Earlier exact citation",request["citation"]["reference"]),
                ("Revised wording","Revised exact citation",reference)):
            def comparison_column():
                heading=text_node(title,{"heading"})
                return heading.parent if heading is not None else None
            ui.reveal_citation(process,window,keyboard,comparison_column,label,"Ordinary comparison "+label)
            def exact_reference():
                heading=text_node(title,{"heading"})
                if heading is None or heading.parent is None:
                    return None
                return next((node for node in ui.nodes(heading.parent) if ui.has(node,api.STATE_SHOWING)
                             and (ui.label(node)==target or quote_words(node)==target)),None)
            ui.wait(process,exact_reference,f"{label} did not expose its exact version reference.")
        keyboard.key("Escape")
        def selected_reader_focused():
            node=text_node("Owner review.txt",{"heading"})
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
            return None
        ui.wait(process,selected_reader_focused,"The first Escape skipped the selected corrected citation.")
        ui.wait(process,corrected_passage,"Returning from comparison did not restore the exact corrected wording.")
        keyboard.key("Escape")
        ui.activate(process,window,keyboard,"Return to draft")
        def unsaved_condition_focused():
            node=ui.field(window,"When")
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) and ui.value(node)==temporary else None
            return None
        try:
            ui.wait(process,unsaved_condition_focused,"Evidence return lost the exact unsaved condition or its focus.")
        except Failed:
            root=doc()
            names={"When","Expected outcome","Inspect evidence","Return to draft","Case name","Decision title"}
            roles={"entry","text","push button","heading"}
            focused={(ui.label(node) if ui.label(node) in names else "other",
                      node.getRoleName() if node.getRoleName() in roles else "other")
                     for node in (ui.nodes(root) if root else ()) if ui.has(node,api.STATE_FOCUSED)}
            named=ui.field(window,"When")
            try:
                value_matches=named is not None and ui.value(named)==temporary
            except Unsupported:
                value_matches=None
            print(f"Native evidence return: focus={sorted(focused)}, condition named={named is not None}, "
                  f"condition value matches={value_matches}",flush=True)
            raise
        ui.wait(process,lambda:ui.has_status(window,"Unsaved changes"),"Evidence return unexpectedly saved the draft.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Normal Quit after checking the corrected source returned an error.")
    with owner(workspace,runtime) as send:
        if send("read_draft",None)["record"]!=latest:
            raise Failed("The same-name evidence comparison changed the saved draft or receipt.")
    print("PRODUCTBRAIN_ORDINARY_SAME_NAME_EVIDENCE_DIRTY_RETURN_PASS",flush=True)
    finish_baseline_phase("source-correction-and-dirty-return")
    # Separate final qualification stage. Earlier checks still observe exactly
    # one approval. Only now does the disposable packaged owner record a new
    # explicit choice for the corrected citation and saved wording.
    second_protection="Existing paid editors keep editing."
    next_case=next(case for case in latest["body"]["cases"] if case["id"]==scope["case_id"])
    if next_case["outcome"]==row["outcome"] or second_protection==protection:
        raise Failed("History qualification needs distinct recorded outcomes and protections.")
    second_request={**scope,"draft":latest["draft"],"draft_revision":latest["revision"],
                    "draft_receipt":latest["receipt"],
                    "locators":[{"reference":reference,"start_line":None,"end_line":None}],
                    "metadata":{**metadata,"outcome":next_case["outcome"],
                                "protections":{"state":"recorded","items":[second_protection]}}}
    history_paths=(approval_db,workspace/"drafts-v1.sqlite3",workspace/"evidence-v1.sqlite3")
    with owner(workspace,runtime) as send:
        previous=send("read_historical_decision",{**scope,"receipt":visible})
        if previous.get("state")!="historical_decision" or previous.get("outcome")!=row["outcome"]:
            raise Failed("The original recorded decision was unavailable before a separate approval.")
        # The historical locator must match the earlier authoritative receipt,
        # not just today's current source or a renderer-supplied reference.
        old_claim=data["basis"]["pins"][0]
        expected_pin={key:old_claim[key] for key in ("reference","source_id","start_line","end_line","digest")}
        if (previous.get("citations")!=[expected_pin] or expected_pin["reference"]==reference
                or expected_pin["digest"]!=sha256(raw).hexdigest()
                or expected_pin["start_line"] is not None or expected_pin["end_line"] is not None):
            raise Failed("The historical citation did not match the earlier approved exact pin.")
        locator={k:expected_pin[k] for k in ("reference","start_line","end_line")}
        old_source=send("read_evidence",{**locator,"include_prior":True})
        if (old_source.get("state")!="passage"
                or old_source["passage"].get("source_id")!=expected_pin["source_id"]
                or old_source["passage"].get("reference")!=expected_pin["reference"]
                or old_source["passage"].get("bytes")!=b64encode(raw).decode("ascii")):
            raise Failed("Cold owner could not read the original exact historical source.")
        try:
            send("read_historical_decision",{**scope,"receipt":visible},authenticated=False)
        except (LocalPeerError,ConnectionError):
            pass
        else:
            raise Failed("Unauthenticated owner IPC returned a historical citation.")
        prepared=send("prepare_baseline",second_request)
        if prepared.get("state")!="review_required" or not prepared.get("review_digest"):
            raise Failed("The separate history candidate could not be reviewed.")
        second=send("approve_baseline",{**second_request,"choice":"approve_selected",
                    "review_digest":prepared["review_digest"],"attempt":"f"*32})
        if second.get("state")!="recorded" or second.get("version")!=2 or second.get("receipt") in (None,visible):
            raise Failed("The packaged owner did not record a distinct second approval.")
        current_archive=send("read_historical_decision",{**scope,"receipt":second["receipt"]})
        if (current_archive.get("state")!="historical_decision" or current_archive.get("outcome")!=next_case["outcome"]
                or current_archive.get("protections")!={"state":"recorded","items":[second_protection]}
                or previous.get("protections")!={"state":"recorded","items":[protection]}):
            raise Failed("The two exact archived owner records were not distinguishable.")
        correction_query={**scope,"receipt":visible,"context":"linked_corrections_now"}
        linked_history=send("read_historical_decision",correction_query)
        correction_rows=linked_history.get("corrections",[])
        if (linked_history.get("state")!="historical_corrections_now" or
                any(linked_history.get(key)!=value for key,value in
                    {**scope,"receipt":visible,"version":1}.items()) or len(correction_rows)!=1 or
                any(correction_rows[0]["original"].get(key)!=value for key,value in expected_pin.items()) or
                correction_rows[0]["original"].get("text")!=raw.decode("utf-8") or
                correction_rows[0]["replacement"].get("reference")!=reference or
                correction_rows[0]["replacement"].get("source_id")!=expected_pin["source_id"] or
                correction_rows[0]["replacement"].get("digest")!=sha256(corrected).hexdigest() or
                correction_rows[0]["replacement"].get("text")!=corrected.decode("utf-8") or
                correction_rows[0].get("links")!=1):
            raise Failed("Receipt-bound historical linked source context did not retain the exact earlier and latest sources.")
        if send("read_historical_decision",{**correction_query,"receipt":second["receipt"]})!={"state":"historical_corrections_now",
                    **scope,"receipt":second["receipt"],"version":2,"corrections":[]}:
            raise Failed("Later independent recorded approval inherited an earlier source correction.")
        for key in ("product","case_id","receipt"):
            if send("read_historical_decision",{**correction_query,key:"0"*32})!={"state":"unavailable"}:
                raise Failed("Historical linked source projection crossed exact receipt scope.")
        try:send("read_historical_decision",correction_query,authenticated=False)
        except (LocalPeerError,ConnectionError):pass
        else:raise Failed("Unauthenticated owner accessed historical linked source context.")
        journal=send("read_baseline_history",scope)
        dates={item["receipt"]:item["recorded_at"] for item in journal["versions"]}
        if set(dates)!={visible,second["receipt"]} or dates[visible]>=dates[second["receipt"]]:
            raise Failed("Exact distinct recorded cutoffs are required.")
        # The packaged authority must independently prove the exact same cutoffs
        # before asking native AT-SPI to observe the rendered projection.
        for receipt in (visible,second["receipt"]):
            query={**scope,"recorded_at":dates[receipt],"effective_at":metadata["effective_from"]}
            projected=send("read_baseline_history",query)
            rows=projected.get("versions",[])
            if (projected.get("state")!="approval_history" or len(rows)!=1
                    or rows[0].get("receipt")!=receipt
                    or projected.get("historical_applicability")!="recorded_interval"):
                raise Failed("The packaged owner did not resolve the exact historical cutoff.")
        if send("read_baseline_history",{**scope,"recorded_at":dates[second["receipt"]],
                    "effective_at":"1900-01-01T00:00:00Z"})!={"state":"unavailable"}:
            raise Failed("The packaged owner substituted a historical selection before the first effective date.")
        # Genuine earlier recorded time before any memo import. The normal
        # WebKit file picker and Retain action below exclusively write it.
        memo_prior=send("read_historical_memos",scope)
        if memo_prior.get("state")!="historical_memos" or memo_prior.get("memos")!=[]:
            raise Failed("The fresh ordinary memo history was not empty.")
        memo_raw=b"Late memo: new context, not approved.\r\n"
        memo_cutoffs={"effective_at":memo_prior["effective_at"],"recorded_at":memo_prior["recorded_at"]}
    history_bytes=tuple(path.read_bytes() for path in history_paths)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_review()
        ui.activate(process,window,keyboard,"Approval history")
        ui.wait(process,lambda:text_node("Approved baseline 2",{"heading"}),"The second archived baseline is not shown.")
        for version,receipt in ((1,visible),(2,second["receipt"])):
            ui.activate(process,window,keyboard,f"Show receipt for baseline {version}")
            if ui.wait(process,receipt_text,"The history items did not expose the exact receipt.")!=receipt:
                raise Failed("The visible history item carried the wrong receipt.")
            ui.activate(process,window,keyboard,f"Hide receipt for baseline {version}")
            ui.wait(process,lambda:ui.button(window,f"Show receipt for baseline {version}",enabled=True),
                    "The receipt disclosure did not collapse before the next history action.")
        ui.activate(process,window,keyboard,"Select historical cutoffs")
        def enter_cutoff(label,value):
            node=ui.tab_to(process,window,keyboard,lambda:ui.field(window,label),label,required=True)
            keyboard.key("ctrl+a")
            keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,label,value,authorized_values={label:value})
            field=ui.wait(process,lambda:ui.field(window,label),"Exact cutoff input is unavailable.")
            if ui.value(field)!=value:
                raise Failed("The exact cutoff input did not retain its UTC value.")
        def cutoff_contains(*expected, absent=()):
            # Native WebKit exposes aria-live status as status bar rather than
            # the generic comparison text roles. Require exact text in the
            # same visible region, including status nodes; no fallback labels.
            state_texts={"Reading exact historical interval…","Recorded interval includes the effective cutoff.",
                "Applicability at this cutoff is unknown.","The recorded interval had ended at this cutoff.",
                "No matching recorded approval is available for these cutoffs."}
            diagnosis={"region":False,"known_states":set(),"expected_texts":0,"unexpected_texts":0}
            def matching():
                root=doc()
                if root is None:
                    return None
                regions=[node for node in ui.nodes(root)
                    if ui.label(node)=="Historical cutoffs" and node.getRoleName() in {"landmark","panel","section","region"}
                    and ui.has(node,api.STATE_VISIBLE)]
                if len(regions)!=1:
                    return None
                region=regions[0]
                words=set()
                diagnosis["region"]=True
                for node in ui.nodes(region):
                    node.clearCache()
                    if ui.has(node,api.STATE_VISIBLE):
                        words.add(ui.label(node).strip())
                        try:
                            words.add(ui.value(node).strip())
                        except Unsupported:
                            pass
                diagnosis.update(known_states=words&state_texts,expected_texts=len(words&set(expected)),
                                 unexpected_texts=len(words&set(absent)))
                return region if set(expected)<=words and not set(absent)&words else None
            try:
                ui.wait(process,matching,"The cutoff region did not show the exact expected historic selection.")
            except Failed:
                print(f"History cutoff diagnostic: region={diagnosis['region']}; "
                      f"states={sorted(diagnosis['known_states'])}; expected_count={diagnosis['expected_texts']}; "
                      f"unexpected_count={diagnosis['unexpected_texts']}",flush=True)
                raise
        enter_cutoff("Recorded cutoff (UTC)",dates[visible])
        enter_cutoff("Effective cutoff (UTC)",metadata["effective_from"])
        ui.activate(process,window,keyboard,"Read historical cutoff")
        cutoff_contains("Recorded interval includes the effective cutoff.",visible,row["outcome"],
                        absent=(second["receipt"],next_case["outcome"]))
        cutoff_contains("Owner approval",visible,row["outcome"],absent=(second["receipt"],next_case["outcome"]))
        inspection="Inspect linked corrections for baseline 1"
        if text_node("Linked source corrections for baseline 1",{"heading"}) is not None:
            raise Failed("Historical linked source context opened without explicit inspection.")
        ui.activate(process,window,keyboard,inspection)
        def correction_heading():
            node=text_node("Linked source corrections for baseline 1",{"heading"})
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
            return None
        ui.wait(process,correction_heading,"Historical correction inspection did not focus its exact heading.")
        cutoff_contains("Linked revisions known at this check, not part of the selected historical cutoff. Their revision dates and materiality are unknown. The recorded decision is unchanged.",visible,row["outcome"],
                        absent=(second["receipt"],next_case["outcome"]))
        check_correction_text("Original linked citation 1",raw)
        check_correction_text("Latest linked revision 1",corrected)
        keyboard.key("Escape")
        def linked_opener(label):
            node=ui.button(window,label,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
            return None
        ui.wait(process,lambda:linked_opener(inspection),"Historical linked source inspection did not restore exact opener.")
        if text_node("Linked source corrections for baseline 1",{"heading"}) is not None:
            raise Failed("Closing historical linked source inspection left separate context visible.")
        cutoff_contains("Recorded interval includes the effective cutoff.",visible,row["outcome"],
                        absent=(second["receipt"],next_case["outcome"]))
        enter_cutoff("Recorded cutoff (UTC)",dates[second["receipt"]])
        ui.activate(process,window,keyboard,"Read historical cutoff")
        cutoff_contains("Recorded interval includes the effective cutoff.",second["receipt"],next_case["outcome"],
                        absent=(visible,row["outcome"]))
        current_inspection="Inspect linked corrections for baseline 2"
        ui.activate(process,window,keyboard,current_inspection)
        cutoff_contains("No explicit correction is linked to the verified recorded citations.",second["receipt"],next_case["outcome"],
                        absent=(visible,row["outcome"]))
        keyboard.key("Escape")
        ui.wait(process,lambda:linked_opener(current_inspection),"Later recorded source inspection did not restore exact opener.")
        enter_cutoff("Effective cutoff (UTC)","1900-01-01T00:00:00Z")
        ui.activate(process,window,keyboard,"Read historical cutoff")
        cutoff_contains("No matching recorded approval is available for these cutoffs.",
                        absent=(visible,second["receipt"],row["outcome"],next_case["outcome"]))
        ui.activate(process,window,keyboard,"Return to approval history")
        def cutoff_return():
            node=ui.button(window,"Select historical cutoffs",enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,cutoff_return,"Returning from cutoffs did not restore the exact opener.")
        ui.wait(process,lambda:text_node("Approved baseline 2",{"heading"}),"History list was not restored.")
        ui.wait(process,lambda:text_node("Approved baseline 1",{"heading"}),"Current recorded list omitted its earlier approval.")
        ui.wait(process,lambda:ui.button(window,"Hide decision for baseline 2",enabled=True),
                "Current recorded history did not retain the last selected receipt.")
        require_surface_text("Recorded decision for baseline 2",next_case["outcome"],"Restored recorded decision")
        # Actual ordinary UI: select the owned disposable file, enter its
        # stated UTC date, and retain it without any helper/fixture write.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(prefix="pb-historical-memo-",dir=cwd) as temp:
            fixtures=Path(temp).resolve(strict=True)
            memo_path=fixtures/"Backdated memo.md"
            memo_path.write_bytes(memo_raw)
            select_native_memo_file(ui,process,window,keyboard,fixtures,memo_path,memo_raw)
            enter_cutoff("Memo stated effective from (UTC)","2020-01-01T00:00:00Z")
            ui.tab_to(process,window,keyboard,lambda:ui.button(window,"Retain memo as evidence",enabled=True),
                      "Retain memo as evidence",required=True)
            keyboard.key("Return")
            check_correction_text("Exact memo text",memo_raw)
        def memo_reference():
            root=doc()
            if root is None:
                return None
            matches=[node for node in ui.nodes(root) if ui.label(node)=="Memo citation reference"
                     and ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)]
            if len(matches)!=1:
                return None
            refs={quote_words(node) for node in ui.nodes(matches[0]) if ui.has(node,api.STATE_VISIBLE)}
            refs={ref for ref in refs if re.fullmatch(r"[0-9a-f]{32}#text",ref)}
            return next(iter(refs)) if len(refs)==1 else None
        memo_ref=ui.wait(process,memo_reference,"The retained memo did not expose exactly one citation.")
        check_correction_text("Memo citation reference",memo_ref.encode("ascii"))
        if tuple(path.read_bytes() for path in history_paths[:2])!=history_bytes[:2]:
            raise Failed("Native memo import mutated the approval journal or saved draft.")
        history_bytes=tuple(path.read_bytes() for path in history_paths)
        def current_memo_button():
            root=doc()
            if root is None:
                return None
            matches=[node for node in ui.nodes(root) if ui.label(node)=="Backdated memo.md" and
                node.getRoleName() in {"push button","toggle button"} and
                all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE))]
            return matches[0] if len(matches)==1 else None
        ui.wait(process,current_memo_button,"Native memo import did not add the exact title to the current view.")
        enter_cutoff("Memo effective cutoff (UTC)",memo_cutoffs["effective_at"])
        enter_cutoff("Memo recorded cutoff (UTC)",memo_cutoffs["recorded_at"])
        ui.activate(process,window,keyboard,"View earlier memo history")
        def memo_view(text,selected=False):
            root=doc()
            if root is None:
                return None
            region=next((node for node in ui.nodes(root) if ui.label(node)=="Memo cutoff view" and
                         node.getRoleName() in {"landmark","panel","section","region"} and ui.has(node,api.STATE_VISIBLE)),None)
            if region is None:
                return None
            words=set()
            for node in ui.nodes(region):
                node.clearCache()
                if ui.has(node,api.STATE_VISIBLE):
                    words.add(ui.label(node).strip())
                    try:
                        words.add(ui.value(node).strip())
                    except Unsupported:
                        pass
            button=current_memo_button()
            if text not in words:
                return None
            if selected:
                return region if button is not None else None
            return region if "No matching memos at these cutoffs." in words and button is None else None
        ui.wait(process,lambda:memo_view("Earlier recorded view"),"Earlier recorded memo view did not exclude the later memo.")
        ui.activate(process,window,keyboard,"Read selected exact memo")
        check_correction_text("Memo citation reference",memo_ref.encode("ascii"))
        check_correction_text("Exact memo text",memo_raw)
        ui.activate(process,window,keyboard,"Return to now")
        ui.wait(process,lambda:memo_view("Current recorded view",True),"Return to now omitted the selected memo.")
        def exact_unreviewed_memo():
            region=memo_view("Current recorded view",True)
            return ui.visible_exact_text(region,"Unreviewed memo") if region is not None else None
        ui.wait(process,exact_unreviewed_memo,
                "Memo history did not expose its exact unreviewed event type in the current recorded view.")
        check_correction_text("Memo citation reference",memo_ref.encode("ascii"))
        check_correction_text("Exact memo text",memo_raw)
        ui.wait(process,lambda:ui.button(window,"Hide decision for baseline 2",enabled=True),
                "Memo navigation changed the last selected historical receipt.")
        compare_label="Compare with previous recorded baseline"
        # The disclosure can be below the fold; require visible semantics,
        # not STATE_SHOWING before Tab scrolls it into the viewport.
        def pair_opener():
            return ui.button(window,compare_label,enabled=True)
        ui.tab_to(process,window,keyboard,pair_opener,compare_label,required=True)
        keyboard.key("Return")
        def focused_pair():
            node=text_node("Compare recorded baselines",{"heading"})
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,focused_pair,"Historical comparison did not focus its heading.")
        require_text("Both decisions are historical. This comparison does not establish what applies now.")
        def exact_archived_text(version,outcome,protected):
            def matching():
                root=doc()
                if root is None:
                    return None
                region=next((node for node in ui.nodes(root) if ui.label(node)==f"Recorded baseline {version}"
                              and ui.has(node,api.STATE_VISIBLE)),None)
                if region is None:
                    return None
                words=set()
                for node in ui.nodes(region):
                    if ui.has(node,api.STATE_VISIBLE):
                        words.add(ui.label(node).strip())
                        try:
                            words.add(ui.value(node).strip())
                        except Unsupported:
                            pass
                return region if {outcome,protected}<=words else None
            ui.wait(process,matching,f"Archived baseline {version} did not show its exact outcome and protection.")
        exact_archived_text(1,row["outcome"],protection)
        exact_archived_text(2,next_case["outcome"],second_protection)
        # Inspect the original approved source, not the linked replacement.
        cite_label="Inspect original citation 1 for baseline 1"
        if text_node("Recorded evidence for baseline 1",{"heading"}) is not None:
            raise Failed("The historical source was shown before explicit disclosure.")
        ui.tab_to(process,window,keyboard,lambda:ui.button(window,cite_label,enabled=True),cite_label,required=True)
        keyboard.key("Return")
        def focused_historical_citation():
            node=text_node("Recorded evidence for baseline 1",{"heading"})
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,focused_historical_citation,"The historical citation did not focus its exact heading.")
        check_correction_text("Original citation reference",expected_pin["reference"].encode("ascii"))
        check_correction_text("Original cited text",raw)
        keyboard.key("Escape")
        def cite_focus_return():
            node=ui.button(window,cite_label,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,cite_focus_return,"Escape did not restore the original historical citation opener.")
        exact_archived_text(1,row["outcome"],protection)
        exact_archived_text(2,next_case["outcome"],second_protection)
        keyboard.key("Escape")
        def historical_focus_return():
            node=pair_opener()
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,historical_focus_return,"Escape did not restore the exact history comparison opener.")
        if text_node("Compare recorded baselines",{"heading"}) is not None:
            raise Failed("Closing comparison left its historical pair visible.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Normal Quit after historical comparison returned an error.")
    with owner(workspace,runtime) as send:
        if (send("read_historical_decision",{**scope,"receipt":visible})!=previous or
                send("read_historical_decision",{**scope,"receipt":second["receipt"]})!=current_archive or
                send("read_historical_decision",correction_query)!=linked_history or
                send("read_draft",None)["record"]!=latest):
            raise Failed("The ordinary history comparison changed a persisted decision or draft.")
        cold_memos=send("read_historical_memos",scope)
        rows=cold_memos.get("memos",[])
        if (cold_memos.get("state")!="historical_memos" or cold_memos.get("product")!=scope["product"]
                or cold_memos.get("case_id")!=scope["case_id"] or len(rows)!=1):
            raise Failed("The cold packaged owner did not preserve one scoped native-imported memo.")
        memo_pin=rows[0]
        past=send("read_historical_memos",{**scope,**memo_cutoffs})
        memo_source=send("read_evidence",{"reference":memo_ref,"start_line":None,"end_line":None})
        if (memo_pin.get("reference")!=memo_ref or memo_pin.get("caption")!="Backdated memo.md"
                or memo_pin.get("authority")!="unreviewed_evidence"
                or memo_pin.get("asserted_effective_from")!="2020-01-01T00:00:00.000000Z"
                or memo_pin.get("recorded_at","")<=memo_prior["recorded_at"]
                or memo_pin.get("digest")!=sha256(memo_raw).hexdigest()
                or past.get("state")!="historical_memos" or past.get("memos")!=[]
                or memo_source.get("passage",{}).get("bytes")!=b64encode(memo_raw).decode("ascii")
                or memo_source.get("passage",{}).get("source_id")!=memo_pin.get("source_id")
                or send("read_baseline_history",scope)!=journal):
            raise Failed("Cold owner did not preserve the exact native-imported memo, cutoffs, and unmodified approval.")
    if tuple(path.read_bytes() for path in history_paths)!=history_bytes:
        raise Failed("The ordinary history comparison changed a persisted database.")
    print("PRODUCTBRAIN_ORDINARY_HISTORICAL_BASELINE_PAIR_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_HISTORICAL_CITATION_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_HISTORICAL_CUTOFFS_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_HISTORICAL_LINKED_CORRECTIONS_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_BACKDATED_MEMO_PASS",flush=True)
    finish_baseline_phase("historical-decisions-and-memo")

    # A distinct late-stage saved-case scenario does not change the prior
    # single-case tests. Create a second ordinary saved case through the
    # authenticated packaged owner, not the fixture or approval store.
    from uuid import uuid4
    sibling={"id":uuid4().hex,"name":"Unreviewed editor","condition":"Other paid editor","outcome":"Retain access"}
    extended_body=deepcopy(latest["body"])
    extended_body["cases"].append(sibling)
    with owner(workspace,runtime) as send:
        extension=send("save_draft",{"revision":latest["revision"],"body":extended_body})
        if extension.get("state")!="saved":
            raise Failed("Could not save an ordinary distinct sibling case.")
        extended=send("read_draft",None)["record"]
        if extended["body"]!=extended_body or extended["receipt"]!=extension["receipt"]:
            raise Failed("Saved sibling identity was not exact.")
        sibling_query={**{k:extended[k] for k in ("product","draft","revision","receipt")},
                       "case_id":scope["case_id"],"baseline_receipt":second["receipt"]}
        comparison=send("read_other_saved_cases",sibling_query)
        if comparison.get("rows")!=[{"case_id":sibling["id"],"name":sibling["name"],"state":"unknown"}]:
            raise Failed("Unknown sibling was not retained separately.")
        if send("read_other_saved_cases",{**sibling_query,"baseline_receipt":visible})!={"state":"unavailable"}:
            raise Failed("Other case comparison accepted a stale selected approval.")
    extended_bytes=tuple(path.read_bytes() for path in history_paths)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_review()
        ui.activate(process,window,keyboard,"Compare with approved baseline")
        ui.activate(process,window,keyboard,"Compare other saved cases")
        ui.wait(process,lambda:text_node("Unreviewed editor",{"heading"}),"Saved sibling was not visible.")
        require_text("No verified matching approval. Effects unknown.")
        require_text("1 of 1 other saved cases. Matching wording does not verify unaffected customers or fulfilled protections.")
        ui.activate(process,window,keyboard,"Hide other saved cases")
        def sibling_focus():
            node=ui.button(window,"Compare other saved cases",enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,sibling_focus,"Closing sibling comparison lost its keyboard opener.")
        if text_node("Unreviewed editor",{"heading"}) is not None:
            raise Failed("Closed sibling comparison retained old content.")
        ui.activate(process,window,keyboard,"Explore private alternatives")
        ui.wait(process,lambda:ui.field(window,"Modeled action"),"Ordinary private model did not load accepted basis.")
        values={"Modeled action":"comment","Modeled object":"document","Modeled actor":"guest",
                "Modeled cohort key":"new-guests","Modeled overlapping cohort key":"enterprise",
                "Protected actor for "+second_protection:"paid-editor",
                "Alternative A modeled outcome":"Guest may add feedback without adding a paid seat.",
                "Alternative B modeled outcome":next_case["outcome"]}
        for label,value in values.items():
            ui.fill(process,window,keyboard,label,value,authorized_values=values,required=True)
        check_label="I explicitly mapped these assumptions to the selected accepted decision. These are not observed behavior or approval."
        def check_named(label):
            return next((node for node in ui.nodes(doc()) if ui.label(node)==label and
                         node.getRoleName() in {"check box","checkbox"}),None)
        check=ui.tab_to(process,window,keyboard,lambda:check_named(check_label),check_label,required=True)
        keyboard.key("space")
        def checked(label,expected):
            node=check_named(label)
            if node is not None:
                node.clearCache()
                return node if node==expected and ui.has(node,api.STATE_CHECKED) else None
        ui.wait(process,lambda:checked(check_label,check),"Owner mapping confirmation did not become checked.")
        preview_journal=workspace/"local-private-variants-v1.sqlite3"
        if preview_journal.exists():
            raise Failed("Unsaved what-if witness needs an uncreated private variant journal.")
        if tuple(path.read_bytes() for path in history_paths)!=extended_bytes:
            raise Failed("Unsaved model input unexpectedly changed approved history.")
        ui.activate(process,window,keyboard,"Load private model")
        # Separate exact live model preview witness, before the incumbent
        # two durable variants/expiry/discard path. No fixtures, no source
        # writes, and native controls return to the original state.
        def trial_region():
            root=doc()
            hits=[node for node in ui.nodes(root) if ui.label(node)=="Unsaved alternative preview"
                  and node.getRoleName() in {"landmark","panel","section","region","grouping"}
                  and ui.has(node,api.STATE_VISIBLE)] if root else []
            return hits[0] if len(hits)==1 else None
        def trial_texts(inside):
            words=set()
            for node in ui.nodes(inside):
                node.clearCache()
                if not ui.has(node,api.STATE_VISIBLE):continue
                words.add(ui.label(node).strip())
                try:words.add(ui.value(node).strip())
                except Unsupported:pass
            return words
        def trial_row(name,expected):
            container=trial_region()
            if container is None:return None
            rows=[node for node in ui.nodes(container) if node.getRoleName()=="list item" and ui.has(node,api.STATE_VISIBLE)]
            matching=[node for node in rows if name in trial_texts(node)]
            return matching[0] if len(matching)==1 and {name,*expected}<=trial_texts(matching[0]) else None
        proposed=values["Alternative A modeled outcome"]
        approved_outcome=next_case["outcome"]
        def check_trial(label,overlap,outcome):
            expected=(("Selected saved case",{("Modeled wording unchanged" if outcome==approved_outcome else "Modeled change"),outcome}),
                      ("Overlapping cohort: enterprise",{overlap,(approved_outcome if overlap=="Excluded in this model" else outcome)}),
                      ("Protected control: paid-editor",{"Recorded protection",second_protection}),
                      ("Unknown customer cohort",{"Unknown","No verified outcome"}),
                      ("Different action extent",{"Outside these assumptions","No verified outcome"}))
            for name,words in expected:
                try:
                    ui.wait(process,lambda:trial_row(name,words),"Live unsaved trial "+label+": exact "+name+" row absent.")
                except Failed:
                    container=trial_region()
                    rows=[node for node in ui.nodes(container) if node.getRoleName()=="list item" and ui.has(node,api.STATE_VISIBLE)] if container else []
                    matches=[node for node in rows if name in trial_texts(node)]
                    named=sum(ui.label(node)==name for node in rows)
                    hits=len(words & trial_texts(matches[0])) if len(matches)==1 else 0
                    print("Live trial diagnostic: "+f"region={container is not None} list_items={len(rows)} exact_title={len(matches)} accessible_name={named} expected_text_hits={hits}/{len(words)} "
                          +f"checking={bool(ui.has_status(window,'Checking the selected assumptions against the current approval…'))} "
                          +f"failed={bool(ui.has_status(window,'The current approval, assumptions or reviewed links could not be verified. No consequences are shown.'))} "
                          +f"model_fields={ui.field(window,'Variant name') is not None}",flush=True)
                    raise
            region=trial_region()
            if region is None or not {"Recorded condition: "+next_case["condition"],
                    "Approved outcome",approved_outcome,"Proposed wording",outcome,
                    "Recorded controls are not proof of fulfillment. No unaffected customer or measured consequence is established."}<=trial_texts(region):
                raise Failed("Live unsaved trial "+label+": exact approved condition/outcome/limitations absent.")
            if preview_journal.exists() or tuple(path.read_bytes() for path in history_paths)!=extended_bytes:
                raise Failed("Live unsaved trial "+label+": private journal or approved bytes changed before explicit Save.")
        check_trial("initial","Modeled change",proposed)
        live_exclude_label="Exclude overlapping modeled cohort from variant"
        live_exclude=ui.tab_to(process,window,keyboard,lambda:check_named(live_exclude_label),live_exclude_label,required=True)
        keyboard.key("space")
        ui.wait(process,lambda:checked(live_exclude_label,live_exclude),"Live overlapping exclusion not checked.")
        check_trial("excluded","Excluded in this model",proposed)
        live_exclude.clearCache()
        if not ui.has(live_exclude,api.STATE_FOCUSED):
            raise Failed("Live unsaved trial stole keyboard focus after exclusion.")
        # Direct outcome choice, then restore A and the unchecked condition
        # so every old durable-variant step below starts exactly as before.
        live_combo=ui.tab_to(process,window,keyboard,lambda:combos("Modeled outcome")[0] if len(combos("Modeled outcome"))==1 else None,
                             "Modeled outcome",required=True)
        keyboard.key("Down")
        keyboard.key("Tab")
        check_trial("alternate wording","Excluded in this model",approved_outcome)
        ui.tab_to(process,window,keyboard,lambda:combos("Modeled outcome")[0] if len(combos("Modeled outcome"))==1 else None,
                  "Modeled outcome",required=True)
        keyboard.key("Up")
        keyboard.key("Tab")
        ui.tab_to(process,window,keyboard,lambda:check_named(live_exclude_label),live_exclude_label,required=True)
        keyboard.key("space")
        def no_exclusion():
            node=check_named(live_exclude_label)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and not ui.has(node,api.STATE_CHECKED):return node
        ui.wait(process,no_exclusion,"Live model did not restore the original overlap condition.")
        check_trial("restored initial","Modeled change",proposed)
        ui.fill(process,window,keyboard,"Variant name","A",authorized_values={"Variant name":"A"},required=True)
        ui.fill(process,window,keyboard,"Expiry (Unix seconds; optional)","1800000000",
                authorized_values={"Expiry (Unix seconds; optional)":"1800000000"},required=True)
        exclude_label="Exclude overlapping modeled cohort from variant"
        exclude=ui.tab_to(process,window,keyboard,lambda:check_named(exclude_label),exclude_label,required=True)
        keyboard.key("space")
        ui.wait(process,lambda:checked(exclude_label,exclude),"Explicit enterprise exclusion not checked.")
        ui.activate(process,window,keyboard,"Save private variant")
        ui.wait(process,lambda:node if (node:=ui.field(window,"Variant name")) is not None and ui.value(node)=="" else None,
                "First private variant did not save.")
        ui.fill(process,window,keyboard,"Variant name","B",authorized_values={"Variant name":"B"},required=True)
        select_item("Modeled outcome",1)
        ui.activate(process,window,keyboard,"Save private variant")
        ui.wait(process,lambda:node if (node:=ui.field(window,"Variant name")) is not None and ui.value(node)=="" else None,
                "Second private variant did not save.")
        select_item("First variant",1)
        select_item("Second variant",2)
        ui.fill(process,window,keyboard,"Evaluation time (Unix seconds)","1799999999",
                authorized_values={"Evaluation time (Unix seconds)":"1799999999"},required=True)
        ui.activate(process,window,keyboard,"Compare variants")
        require_text("Simulation only. Unknown and different-extent rows do not establish unaffected customer behavior.")
        def comparison_focus():
            heading=text_node("Modeled comparison",{"heading"})
            if heading is not None:
                heading.clearCache()
                if ui.has(heading,api.STATE_FOCUSED) and ui.has(heading,api.STATE_SHOWING):return heading
        ui.wait(process,comparison_focus,"Comparing variants did not focus the actual results heading.")
        # Prior hosted verification exposed the comparison disclaimer but did
        # not find the bare <strong> ID. The independently readable heading/
        # paragraph structure now permits strict scoped row verification,
        # including accepted protection, unknown/exclusion and evidence.
        def modeled_row(title,row_id,expected):
            root=doc()
            heading=ui.find(root,title,{"heading"}) if root else None
            if heading is None:return None
            item=heading.parent
            for _ in range(5):
                if item is None or item.getRoleName()=="list item":break
                item=item.parent
            if item is None or item.getRoleName()!="list item":return None
            allowed={"paragraph","static","text","label","description term","description value","term","definition"}
            texts=set()
            for node in ui.nodes(item):
                if node.getRoleName() not in allowed or not ui.has(node,api.STATE_VISIBLE):continue
                texts.add(ui.label(node))
                try:texts.add(ui.value(node).strip())
                except Unsupported:pass
            required={"Row reference: "+row_id,*expected}
            return item if required<=texts else None
        pin_ref=current_archive["citations"][0]["reference"]
        control_text="protected · "+second_protection+" · accepted control"
        unknown_text="unknown · Unknown · cohort not recorded"
        excluded_text="unchanged · "+next_case["outcome"]+" · excluded"
        expected_rows=(
            ("Protected control: paid-editor","protection-0",("Current: "+second_protection,"A: "+control_text,"B: "+control_text,"Evidence: "+pin_ref)),
            ("Unknown customer cohort","unknown-cohort",("Current: Unknown","A: "+unknown_text,"B: "+unknown_text,"Evidence: "+pin_ref)),
            ("Overlapping cohort: enterprise","secondary-cohort",("Current: "+next_case["outcome"],"A: "+excluded_text,"B: "+excluded_text,"Evidence: "+pin_ref)),
        )
        for title,row_id,values in expected_rows:
            try:
                ui.wait(process,lambda:modeled_row(title,row_id,values),"Installed comparison did not expose exact scoped modeled row: "+row_id)
            except Failed:
                root=doc()
                heading=ui.find(root,title,{"heading"}) if root else None
                role_counts={}
                present=set()
                for node in ui.nodes(root) if root else ():
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    role=node.getRoleName()
                    role_counts[role]=role_counts.get(role,0)+1
                    for expected_text in ("Row reference: "+row_id,*values):
                        try: exposed=ui.label(node)==expected_text or ui.value(node).strip()==expected_text
                        except Unsupported: exposed=ui.label(node)==expected_text
                        if exposed:present.add(expected_text)
                print("Modeled row accessibility diagnostic: "+str({"title_found":heading is not None,
                    "role_counts":role_counts,"exact_required_texts_found":len(present),"required":1+len(values)}),flush=True)
                raise
        require_text("First variant exclusions: enterprise · Second variant exclusions: enterprise")
        selected_label="Select "+scope["case_id"]+" for draft preview"
        selected=ui.tab_to(process,window,keyboard,lambda:check_named(selected_label),selected_label,required=True)
        keyboard.key("space")
        ui.wait(process,lambda:checked(selected_label,selected),"Exact selected preview row not checked.")
        ui.activate(process,window,keyboard,"Preview selected changes")
        require_text("Draft preview only: "+scope["case_id"]+" → Guest may add feedback without adding a paid seat.")
        matrix_label="Fixed matrix layout"
        matrix=ui.tab_to(process,window,keyboard,lambda:check_named(matrix_label),matrix_label,required=True)
        keyboard.key("space")
        ui.wait(process,lambda:checked(matrix_label,matrix),"Fixed comparison did not become checked.")
        table=ui.wait(process,lambda:ui.find(doc(),"Modeled variant matrix",{"table"}) if doc() else None,
                "Fixed comparison did not expose the named semantic table.")
        # Actual fixed-layout rows must still expose the same IDs, controls,
        # unknown/excluded outcomes and evidence; not just table presence.
        def table_texts(expected):
            current_table=ui.find(doc(),"Modeled variant matrix",{"table"}) if doc() else None
            if current_table is None:return None
            found=set()
            for node in ui.nodes(current_table):
                if not ui.has(node,api.STATE_VISIBLE):continue
                if node.getRoleName() not in {"paragraph","static","text","label","table cell","table row header","table column header","row header","column header","heading","description term","description value"}:continue
                found.add(ui.label(node))
                try:found.add(ui.value(node).strip())
                except Unsupported:pass
            return current_table if expected<=found else None
        all_expected={value for _,row_id,values in expected_rows for value in ("Row reference: "+row_id,*values)}
        ui.wait(process,lambda:table_texts(all_expected),"Fixed matrix lost one or more exact original modeled row IDs, outcomes or evidence.")
        eval_label="Evaluation time (Unix seconds)"
        eval_field=ui.tab_to(process,window,keyboard,lambda:ui.field(window,eval_label),eval_label,required=True)
        if ui.value(eval_field)!="1799999999":
            raise Failed("Comparison did not preserve prior explicit modeled time.")
        keyboard.key("ctrl+a")
        keyboard.key("BackSpace")
        ui.fill(process,window,keyboard,eval_label,"1800000000",authorized_values={eval_label:"1800000000"},required=True)
        ui.activate(process,window,keyboard,"Compare variants")
        require_text("Simulation only. Unknown and different-extent rows do not establish unaffected customer behavior.")
        if ui.button(window,"Preview selected changes",enabled=True) is not None or check_named(selected_label) is not None:
            raise Failed("Expired variant retained a selectable changed row.")
        ui.activate(process,window,keyboard,"Prepare private local copy of first variant")
        copied=ui.wait(process,lambda:ui.field(window,"Local copy only"),"Explicit private variant copy did not appear.")
        lifted=json.loads(ui.value(copied))
        if (lifted.get("format")!="productbrain-private-variant-v1" or lifted.get("edit",{}).get("label")!="A"
                or lifted["edit"].get("excludes")!=["enterprise"] or lifted["edit"].get("expires_at")!=1800000000):
            raise Failed("Local copy was not the exact selected private variant.")
        ui.activate(process,window,keyboard,"Discard only first variant")
        ui.wait(process,lambda:ui.has_status(window,"First variant discarded. Other variants and approved decision remain."),
                "Explicit discard of first variant was not recorded.")
        keyboard.key("Escape")
        ui.wait(process,lambda:ui.button(window,"Compare with approved baseline",enabled=True),"Product Diff did not return to review.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after sibling comparison failed.")
    with owner(workspace,runtime) as send:
        what_if_request={"scope":{k:v for k,v in sibling_query.items() if k!="baseline_receipt"},
            "baseline_receipt":second["receipt"],"mapping":{
            "action":"comment","object":"document","actor":"guest","cohort":"new-guests","secondary_cohort":"enterprise","extent":"single",
            "condition":next_case["condition"],"outcome":next_case["outcome"],
            "controls":[{"actor":"paid-editor","text":second_protection}],"exclusions":[],
            "options":[{"outcome":"Guest may add feedback without adding a paid seat.","effects":[]},
                       {"outcome":next_case["outcome"],"effects":[]}],"confirmed":True}}
        saved_mapping=send("local_what_if",{k:v for k,v in {**what_if_request,"action":"basis"}.items() if k!="mapping"})
        if saved_mapping.get("remembered")!=what_if_request["mapping"]:
            raise Failed("Cold model mapping did not recover exact owner inputs.")
        variants=send("local_what_if",{**what_if_request,"action":"model"})
        if (variants.get("state")!="model_ready" or len(variants["variants"])!=1
                or variants["variants"][0]["edit"]["label"]!="B"
                or variants["digest"]!=lifted.get("base_digest") or variants["variants"][0]["id"]==lifted.get("variant")):
            raise Failed("Cold owner did not retain only the second private variant.")
        surviving=send("local_what_if",{**what_if_request,"action":"simulate","variant":variants["variants"][0]["id"],"at":1800000000})
        if (surviving.get("state")!="simulated" or not any(r["state"]=="protected" and r["outcome"]==second_protection for r in surviving["cases"])
                or not any(r["state"]=="unknown" for r in surviving["cases"])):
            raise Failed("Cold simulation lost exact protection or unknown cohort.")
        if send("local_what_if",{**what_if_request,"baseline_receipt":visible,"action":"model"})!={"state":"unavailable"}:
            raise Failed("Ordinary model accepted a stale baseline.")
        # Same real packaged owner, wrong approved receipt and foreign draft
        # binding: fail closed without changing any journal, not a renderer
        # acknowledgement. Late-response ordering has separate browser proof.
        trial_payload={**what_if_request,"action":"trial","digest":variants["digest"],
                      "change":{"outcome":what_if_request["mapping"]["options"][0]["outcome"],"excludes":["enterprise"],"expires_at":None}}
        prior_trial_bytes=(workspace/"local-private-variants-v1.sqlite3").read_bytes()
        current_trial=send("local_what_if",trial_payload)
        if (current_trial.get("state")!="trial_preview" or current_trial.get("baseline_receipt")!=second["receipt"]
                or current_trial.get("unaffected")!="not_established"
                or send("local_what_if",{**trial_payload,"baseline_receipt":visible})!={"state":"unavailable"}
                or send("local_what_if",{**trial_payload,"scope":{**trial_payload["scope"],"receipt":latest["receipt"]}})!={"state":"unavailable"}
                or (workspace/"local-private-variants-v1.sqlite3").read_bytes()!=prior_trial_bytes):
            raise Failed("Installed live trial accepted stale/foreign scope or changed private variant bytes.")
        if (send("read_draft",None)["record"]!=extended
                or send("read_historical_decision",{**scope,"receipt":second["receipt"]})!=current_archive
                or send("read_other_saved_cases",sibling_query)!=comparison):
            raise Failed("Sibling comparison changed a durable record.")
    if tuple(path.read_bytes() for path in history_paths)!=extended_bytes:
        raise Failed("Sibling comparison changed a persisted database.")
    print("PRODUCTBRAIN_ORDINARY_OTHER_SAVED_CASES_PASS",flush=True)
    private_variants_path=workspace/"local-private-variants-v1.sqlite3"
    private_variants_bytes=private_variants_path.read_bytes()
    print("PRODUCTBRAIN_ORDINARY_PRIVATE_WHAT_IF_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_UNSAVED_WHAT_IF_TRIAL_PASS",flush=True)
    finish_baseline_phase("other-cases-and-what-if")

    # Independent new same-approval correction chain after the history proof.
    # Both additions enter through the packaged owner on disposable evidence.
    # No scan, materiality classification, or approval is implied.
    # Sibling scenario deliberately saved a new draft revision; bind the
    # reawakening to that current exact draft and unchanged active case.
    diff_scope={**{k:extended[k] for k in ("product","draft","revision","receipt")},
                "case_id":scope["case_id"]}
    if extended["body"]["active_case"]!=scope["case_id"]:
        raise Failed("The sibling save changed the selected case.")
    deferrals_path=workspace/"correction-attention-v1.sqlite3"
    with owner(workspace,runtime) as send:
        intermediate=send("add_evidence",{"caption":"Owner review.txt",
            "bytes":b64encode(b"Intermediate linked review.\r\n").decode("ascii"),"replaces":reference})
        if intermediate.get("state")!="added" or intermediate.get("reference") in (None,reference):
            raise Failed("Intermediate correction was not retained by the packaged owner.")
        event=send("read_current_correction_deferral",None)
        if event.get("deferred") is not False or event.get("correction")!="linked_source_correction":
            raise Failed("An earlier approval's deferral suppressed a new exact correction.")
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Home")
        ui.activate(process,window,keyboard,"Defer this correction")
        ui.activate(process,window,keyboard,"Confirm correction deferral")
        ui.wait(process,lambda:ui.has_status(window,"This exact correction is deferred until it changes. The approved decision still needs review."),
                "The intermediate exact correction deferral did not appear.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after correction deferral returned an error.")
    with owner(workspace,runtime) as send:
        prior=send("read_current_correction_deferral",None)
        if prior.get("deferred") is not True or prior.get("event")!=event["event"]:
            raise Failed("The intermediate deferral did not survive restart.")
        old_deferrals=deferrals_path.read_bytes()
        final_correction=send("add_evidence",{"caption":"Owner review.txt",
            "bytes":b64encode(b"Later linked review.\r\n").decode("ascii"),"replaces":intermediate["reference"]})
        if final_correction.get("state")!="added":
            raise Failed("The later linked correction was not retained.")
        changed=send("read_current_correction_deferral",None)
        change_preview=send("preview_diff_source_correction",diff_scope).get("source_correction",{})
        if (change_preview.get("previous_receipt")!=second["receipt"]
                or change_preview.get("original")!={"reference":reference,"start_line":None,"end_line":None,"text":corrected.decode("ascii")}
                or change_preview.get("replacement")!={"reference":final_correction["reference"],"text":"Later linked review.\r\n"}):
            raise Failed("The later correction was not anchored to the exact second approval and latest source.")
        new_attention=send("read_attention",None)
        if (new_attention.get("current_decision")!="review_needed"
                or new_attention.get("current_reason")!="linked_source_correction"
                or new_attention.get("view",{}).get("quiet") is not False
                or new_attention.get("view",{}).get("coverage")!="not_checked"):
            raise Failed("A distinct correction did not preserve the review and unknown scan coverage.")
        if (changed.get("event")==prior["event"] or changed.get("deferred") is not False
                or changed.get("earlier_deferral")!=prior["prior_deferral"]
                or changed.get("change")!="different_linked_revision_or_approval"
                or changed!=send("read_current_correction_deferral",None)):
            raise Failed("A changed linked correction did not preserve the earlier deferral without inheriting it.")
    new_evidence_bytes=(workspace/"evidence-v1.sqlite3").read_bytes()
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Home")
        notice=("The linked correction no longer matches the earlier deferral recorded at "+
                prior["prior_deferral"]["recorded"]+". Review the latest revision; whether it materially changes the decision is unknown.")
        def exact_visible_notice():
            root=doc()
            if root is not None:
                for node in ui.nodes(root):
                    if node.getRoleName() not in {"status bar","paragraph","static","text","label"} or not ui.has(node,api.STATE_VISIBLE):
                        continue
                    if ui.label(node)==notice:
                        return True
                    try:
                        if ui.value(node).strip()==notice:
                            return True
                    except Unsupported:
                        pass
            return None
        ui.wait(process,exact_visible_notice,"Home omitted earlier exact deferral or unknown materiality.")
        ui.wait(process,lambda:ui.button(window,"Defer this correction",enabled=True),"The new correction was still deferred.")
        ui.activate(process,window,keyboard,"Review in Product")
        ui.wait(process,lambda:ui.has_status(window,"The selected case’s approved decision needs review."),
                "The changed correction did not return to the exact Product review.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after reawakened correction returned an error.")
    if (deferrals_path.read_bytes()!=old_deferrals or approval_db.read_bytes()!=extended_bytes[0]
            or (workspace/"drafts-v1.sqlite3").read_bytes()!=extended_bytes[1]
            or (workspace/"evidence-v1.sqlite3").read_bytes()!=new_evidence_bytes):
        raise Failed("A read of the later correction changed the earlier deferral or approval/draft.")
    print("PRODUCTBRAIN_ORDINARY_CORRECTION_REAWAKENING_PASS",flush=True)
    finish_baseline_phase("correction-reawakening")
    # Actual owner observation intake: separate explicit observation receipts,
    # same cause and exact attached revision; distinct blocking question.
    def owner_observation(send,command):
        prepared=send("attention_observations",{"action":"preview","command":command})
        if prepared.get("state")!="observation_preview" or not prepared.get("quotes"):
            raise Failed("Owner observation preview did not resolve its exact attached evidence.")
        stored=send("attention_observations",{"action":"commit","command":command,
            "choice":"record_owner_observation","token":prepared["token"],"attempt":uuid4().hex})
        if stored.get("state")!="recorded":
            raise Failed("Explicit owner observation was not recorded.")
        return prepared,stored
    with owner(workspace,runtime) as send:
        policy=send("add_evidence",{"caption":"Owner invitations.md",
            "bytes":b64encode(b"Earlier invitations excluded.\r\n").decode("ascii"),"replaces":None})["reference"]
        blocker=send("add_evidence",{"caption":"Owner billing.md",
            "bytes":b64encode(b"Billing unresolved.\r\n").decode("ascii"),"replaces":None})["reference"]
        observations=[]
        for _ in range(3):
            _,row_ob=owner_observation(send,{"kind":"observe","reference":policy,"question":"Review earlier invitations","category":"question"})
            observations.append(row_ob["receipt"])
        if len(set(observations))!=3:
            raise Failed("The owner observation journal did not record three distinct receipts.")
        owner_observation(send,{"kind":"observe","reference":blocker,"question":"Resolve billing blocker","category":"blocker"})
        grouped=send("attention_observations",{"action":"read"})
        items=grouped["groups"]
        if len(items)!=2 or items[0]["observations"]!=3 or items[1]["category"]!="blocker" or grouped.get("coverage")!="not_checked":
            raise Failed("Owner evidence intake did not group three observations and a distinct blocker.")
        cause=items[0]["cause"]
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Home")
        ui.wait(process,lambda:text_node("Review earlier invitations",{"heading"}),"Ordinary grouped invitation question missing.")
        ui.wait(process,lambda:text_node("Resolve billing blocker",{"heading"}),"Distinct blocking question missing.")
        require_text("Blocker reported by owner (effects unverified).")
        require_text("3 recorded observations")
        ui.wait(process,lambda:text_node("2 questions for review",{"heading"}),"Three observations plus separate blocker did not form exactly two visible questions.")
        ui.activate(process,window,keyboard,"Defer: Review earlier invitations")
        ui.fill(process,window,keyboard,"Deferral reason","Wait for owner policy review",
            authorized_values={"Deferral reason":"Wait for owner policy review"},required=True)
        ui.activate(process,window,keyboard,"Preview owner action")
        ui.wait(process,lambda:text_node("Exact evidence for review",{"heading"}),"The deferral did not show exact evidence.")
        ui.activate(process,window,keyboard,"Confirm owner action")
        ui.wait(process,lambda:ui.has_status(window,"Owner observation recorded."),"Owner deferral was not confirmed.")
        ui.wait(process,lambda:text_node("1 questions for review",{"heading"}),"Deferral did not leave only the distinct blocker for review.")
        require_text("Deferred until owner-reviewed material change")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after grouped owner deferral failed.")
    with owner(workspace,runtime) as send:
        deferred=send("attention_observations",{"action":"read"})["groups"][0]
        if not deferred.get("deferred") or deferred.get("observations")!=3:
            raise Failed("Grouped deferral did not survive restart.")
        fmt=send("add_evidence",{"caption":"Owner invitations.md",
            "bytes":b64encode(b"Earlier invitations excluded.\n").decode("ascii"),"replaces":policy})["reference"]
        preview,_=owner_observation(send,{"kind":"classify","cause":cause,"reference":fmt,
            "question":"Review earlier invitations","classification":"formatting","reason":"Line endings only"})
        if [quote["text"] for quote in preview["quotes"]]!=["Earlier invitations excluded.\r\n","Earlier invitations excluded.\n"]:
            raise Failed("Formatting review did not show exact old and new passages.")
        formatted=send("attention_observations",{"action":"read"})["groups"][0]
        if not formatted["deferred"] or formatted["generation"]!=deferred["generation"]:
            raise Failed("Owner-marked formatting incorrectly reopened a question.")
    # Prove the no-change path on the actual ordinary cold UI too, before
    # introducing the material exception. A backend receipt is insufficient.
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Home")
        ui.wait(process,lambda:text_node("1 questions for review",{"heading"}),"Formatting-only review incorrectly reawakened an ordinary question.")
        ui.wait(process,lambda:text_node("Review earlier invitations",{"heading"}),"The deferred question was lost after formatting review.")
        ui.wait(process,lambda:text_node("Resolve billing blocker",{"heading"}),"The distinct blocker was lost after formatting review.")
        require_text("Owner marked formatting only: Line endings only")
        require_text("Deferred until owner-reviewed material change")
        require_text("Earlier deferral: Wait for owner policy review · "+deferred["earlier_deferral"]["recorded"])
        if ui.has_status(window,"Returned after owner-reviewed material change.") or ui.button(window,"Defer: Review earlier invitations",enabled=True):
            raise Failed("The formatting-only decision exposed a reawakened question.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after ordinary formatting review failed.")
    with owner(workspace,runtime) as send:
        mat=send("add_evidence",{"caption":"Owner invitations.md",
            "bytes":b64encode(b"Earlier invitations included.\n").decode("ascii"),"replaces":fmt})["reference"]
        preview,_=owner_observation(send,{"kind":"classify","cause":cause,"reference":mat,
            "question":"Review changed earlier invitation exception","classification":"material","reason":"Earlier invitations now included"})
        if [quote["text"] for quote in preview["quotes"]]!=["Earlier invitations excluded.\n","Earlier invitations included.\n"]:
            raise Failed("Material review did not show exact old and new passages.")
        reopened=send("attention_observations",{"action":"read"})["groups"]
        if (len(reopened)!=2 or reopened[0]["deferred"] or reopened[0]["generation"]!=deferred["generation"]+1
                or reopened[0]["earlier_deferral"]!=deferred["earlier_deferral"] or reopened[1]!=items[1]):
            raise Failed("Material review did not preserve one reawakened question and its prior deferral.")
    observation_path=workspace/"owner-attention-observations-v1.sqlite3"
    observation_bytes=observation_path.read_bytes()
    witness_bytes=tuple(path.read_bytes() for path in history_paths)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Home")
        ui.wait(process,lambda:text_node("Review changed earlier invitation exception",{"heading"}),"One materially reviewed question did not reopen.")
        ui.wait(process,lambda:text_node("Resolve billing blocker",{"heading"}),"Unrelated blocker was lost.")
        ui.wait(process,lambda:text_node("2 questions for review",{"heading"}),"Material review did not reawaken exactly one visible question alongside the distinct blocker.")
        require_text("Returned after owner-reviewed material change.")
        require_text("Owner marked material: Earlier invitations now included")
        require_text("3 recorded observations")
        require_text("Earlier deferral: Wait for owner policy review · "+deferred["earlier_deferral"]["recorded"])
        if text_node("Review earlier invitations",{"heading"}) is not None:
            raise Failed("The previous question was duplicated.")
        ui.activate(process,window,keyboard,"Inspect evidence: Review changed earlier invitation exception")
        ui.wait(process,lambda:text_node("Exact evidence for review",{"heading"}),"The ordinary evidence access was unavailable.")
        for text in ("Earlier invitations excluded.","Earlier invitations included."):
            def visible_quote():
                root=doc()
                return next((node for node in ui.nodes(root) if ui.has(node,api.STATE_VISIBLE)
                             and quote_words(node)==text),None) if root else None
            ui.wait(process,visible_quote,"An exact reviewed evidence passage was missing.")
        ui.activate(process,window,keyboard,"Close owner review")
        def returned_group():
            node=ui.button(window,"Inspect evidence: Review changed earlier invitation exception",enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):
                    return node
            return None
        ui.wait(process,returned_group,"Closing grouped evidence lost its exact keyboard opener.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after group reentry failed.")
    if observation_path.read_bytes()!=observation_bytes or tuple(path.read_bytes() for path in history_paths)!=witness_bytes:
        raise Failed("Ordinary grouped review changed durable observations, draft, approval or evidence.")
    print("PRODUCTBRAIN_ORDINARY_GROUPED_OWNER_OBSERVATIONS_PASS",flush=True)
    finish_baseline_phase("grouped-owner-observations")
    # Explicit local lineage against exact saved case, no imported policy acceptance.
    import sqlite3
    from contextlib import closing
    lineage_evidence_path=workspace/"evidence-v1.sqlite3"
    with closing(sqlite3.connect(lineage_evidence_path.as_uri()+"?mode=ro",uri=True)) as old_lineage_db:
        lineage_existing=old_lineage_db.execute("SELECT * FROM evidence_revisions ORDER BY revision").fetchall()
    with owner(workspace,runtime) as send:
        saved_lineage=send("read_draft",None)["record"]
        body=saved_lineage["body"]
        if len(body["cases"])<2:
            raise Failed("Expected the earlier verified sibling case without changing the saved draft.")
        selected=saved_lineage["body"]["active_case"]
        sibling=next(r["id"] for r in saved_lineage["body"]["cases"] if r["id"]!=selected)
        binding={k:saved_lineage[k] for k in ("product","draft","revision","receipt")}
        binding["case_id"]=selected
        def append_lineage(caption,raw,prior=None):
            out=send("add_evidence",{"caption":caption,"bytes":b64encode(raw).decode("ascii"),"replaces":prior})
            if out.get("state")!="added":
                raise Failed("Exact lineage source could not be retained.")
            return out["reference"]
        a=append_lineage("Lineage Plan.md",b"Original independent A: 14 customer requests.\r\n")
        b=append_lineage("Lineage Plan.md",b"Independent B.\n")
        c=append_lineage("Derived lineage.md",b"Derived A.\n")
        d=append_lineage("Unknown lineage.md",b"Unknown D.\n")
        e=append_lineage("Lineage correction.md",b"Corrected A: 12 customer requests.\n",a)
        choices=send("list_evidence_lineage",{"product":binding["product"]})
        state=choices.get("state")
        if state!="lineage_choices" or not isinstance(choices.get("sources"),list):
            safe_state=state if state in ("lineage_choices","unavailable","no_saved_case") else "unexpected"
            raise Failed("Descriptor-scoped lineage choices unavailable through installed owner (state: "+safe_state+").")
        sources={r["reference"]:{k:r[k] for k in ("reference","source_id","content_sha")} for r in choices["sources"]}
        for ref,relation,parent in ((a,"independent",None),(b,"independent",None),(c,"derivation",a),(e,"correction",a)):
            result=send("record_evidence_lineage",{"binding":binding,"source":sources[ref],"relation":relation,
                                                   "parent":sources[parent] if parent else None})
            if result.get("state")!="lineage":
                raise Failed("Exact owner lineage classification failed.")
        if (result["known_origins"],result["revision_count"],result["unknown_independence"])!=(2,4,0):
            raise Failed("Derived/corrected passages inflated the origin count.")
        if send("read_evidence_lineage",{"binding":{**binding,"case_id":sibling}})["quotes"]!=[]:
            raise Failed("Lineage crossed the selected case.")
        if send("read_evidence_lineage",{"binding":{**binding,"product":"f"*32}})!={"state":"unavailable"}:
            raise Failed("Lineage crossed product authority.")
    exact_lineage_draft=(workspace/"drafts-v1.sqlite3").read_bytes()
    exact_lineage_approval=approval_db.read_bytes()
    case_position=1+next(i for i,row_l in enumerate(choices["cases"]) if row_l["id"]==selected)
    source_position=1+next(i for i,row_l in enumerate(choices["sources"]) if row_l["reference"]==d)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Evidence")
        ui.activate(process,window,keyboard,"Evidence origins and coverage")
        select_item("Saved case for evidence lineage",case_position)
        select_item("Source revision",source_position)
        ui.activate(process,window,keyboard,"Preview selected revision")
        ui.wait(process,lambda:text_node("Unknown lineage.md",{"heading"}),"Selected exact unknown source was not previewed.")
        ui.activate(process,window,keyboard,"Close exact passage")
        def preview_return():
            button=ui.button(window,"Preview selected revision",enabled=True)
            if button is not None:
                button.clearCache()
                if all(ui.has(button,state) for state in (api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED)):return button
            return None
        ui.wait(process,preview_return,"Closing selected revision lost its exact showing preview opener.")
        confirm_label="I reviewed this exact relationship and the selected saved case."
        def confirmation():
            root=doc()
            if root is None:return None
            items=[node for node in ui.nodes(root) if node.getRoleName()=="check box" and ui.label(node)==confirm_label and
                   all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE))]
            return items[0] if len(items)==1 else None
        def checked_confirmation(checked):
            item=confirmation()
            if item is not None:
                item.clearCache()
                if (ui.has(item,api.STATE_SHOWING) and ui.has(item,api.STATE_FOCUSED)
                        and ui.has(item,api.STATE_CHECKED)==checked):return item
            return None
        ui.tab_to(process,window,keyboard,confirmation,"Exact lineage choice",required=True)
        ui.wait(process,lambda:checked_confirmation(False),"Exact named lineage checkbox did not expose unchecked showing focus.")
        # X11's real keysym is lowercase space (0x20); uppercase Space
        # resolves to NoSymbol and can silently leave the action disabled.
        keyboard.key("space")
        ui.wait(process,lambda:checked_confirmation(True),"Exact named lineage checkbox did not become checked under genuine keyboard focus.")
        def record_lineage_button():
            button=ui.button(window,"Record evidence lineage",enabled=True)
            if button is not None:
                button.clearCache()
                if ui.has(button,api.STATE_VISIBLE) and ui.has(button,api.STATE_FOCUSABLE):return button
            return None
        ui.tab_to(process,window,keyboard,record_lineage_button,"Record evidence lineage",required=True)
        item=record_lineage_button()
        if item is None or not ui.has(item,api.STATE_SHOWING) or not ui.has(item,api.STATE_FOCUSED):
            raise Failed("Lineage record action did not receive exact showing keyboard focus.")
        keyboard.key("Return")
        ui.wait(process,lambda:ui.has_status(window,"Lineage recorded for this saved case. No product decision approved."),"Ordinary owner lineage record was not acknowledged.")
        ui.activate(process,window,keyboard,"Read original passage for Derived lineage.md")
        ui.wait(process,lambda:text_node("Original passage",{"heading"}),"Original citation was unavailable.")
        def lineage_original():
            root=doc()
            return next((node for node in ui.nodes(root) if ui.has(node,api.STATE_VISIBLE)
                         and quote_words(node)=="Original independent A: 14 customer requests."),None) if root else None
        ui.wait(process,lineage_original,"Exact original lineage quotation was missing.")
        ui.activate(process,window,keyboard,"Close exact passage")
        def original_return():
            node=ui.button(window,"Read original passage for Derived lineage.md",enabled=True)
            if node is not None:
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) else None
        ui.wait(process,original_return,"Closing original wording lost the exact keyboard opener.")
        ui.activate(process,window,keyboard,"Compare original and revised report for Lineage correction.md")
        ui.wait(process,lambda:text_node("Original report",{"heading"}),"Original report label unavailable.")
        ui.wait(process,lambda:text_node("Revised report",{"heading"}),"Revised report label unavailable.")
        ui.wait(process,lineage_original,"Original numeric report was not shown separately.")
        def revised_report():
            root=doc()
            return next((node for node in ui.nodes(root) if ui.has(node,api.STATE_VISIBLE)
                         and quote_words(node)=="Corrected A: 12 customer requests."),None) if root else None
        ui.wait(process,revised_report,"Revised numeric report was not shown separately.")
        require_text("2 distinct owner-classified origins")
        require_text("5 exact revisions")
        require_text("1 with unknown independence")
        ui.activate(process,window,keyboard,"Close report comparison")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:raise Failed("Quit after lineage review failed.")
    with owner(workspace,runtime) as send:
        result=send("read_evidence_lineage",{"binding":binding})
        if (result.get("known_origins"),result.get("revision_count"),result.get("unknown_independence"))!=(2,5,1):
            raise Failed("Cold lineage classification counts changed or were inflated.")
        if any(q["reverse_cases"]!=[{"case_id":selected,"name":next(r["name"] for r in choices["cases"] if r["id"]==selected)}] for q in result["quotes"]):
            raise Failed("Reverse lineage linked an unrelated saved case.")
        if (len(result.get("coverage",{}).get("objects",[{}])[0].get("inputs",[]))!=4
                or next(q for q in result["quotes"] if q["source"]["reference"]==a)["revision_state"]!="stale"):
            raise Failed("Coverage counted one corrected source twice or hid its historical revision.")

        if send("read_evidence_lineage",{"binding":{**binding,"case_id":sibling}})["quotes"]!=[]:
            raise Failed("Cold lineage crossed case authority.")
        old=send("read_evidence",{"reference":a,"start_line":1,"end_line":1})
        if old["passage"]["bytes"]!=b64encode(b"Original independent A: 14 customer requests.\r\n").decode("ascii"):
            raise Failed("Cold original bytes changed.")
    # Deliberately corrupt only the disposable retained passage while the owner
    # is closed. Ordinary UI must withhold counts instead of treating it empty.
    import sqlite3
    lineage_db=workspace/"evidence-v1.sqlite3"
    with sqlite3.connect(lineage_db) as fault:
        changed=fault.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?",
                              (b"Damaged original.",binding["product"],a.removesuffix("#text")))
        if changed.rowcount!=1:raise Failed("Exact lineage fault target missing.")
    try:
        # Diagnose the same cold packaged read and exact saved-case binding
        # before checking renderer accessibility. A backend error is not a
        # missing AT-SPI status and is never accepted as partial evidence.
        with owner(workspace,runtime) as send:
            partial_choices=send("list_evidence_lineage",{"product":binding["product"]})
            if (partial_choices.get("state")!="lineage_choices" or not partial_choices.get("partial")
                    or partial_choices.get("binding")!={k:v for k,v in binding.items() if k!="case_id"}):
                raise Failed("Cold damaged lineage did not retain the exact saved case choice.")
            partial_case_position=1+next((i for i,row in enumerate(partial_choices["cases"]) if row["id"]==selected),-1)
            if not partial_case_position:raise Failed("Cold damaged lineage omitted the selected neutral saved case.")
            partial=send("read_evidence_lineage",{"binding":binding})
            if (partial.get("state")!="lineage" or partial.get("partial") is not True
                    or (partial.get("known_origins"),partial.get("revision_count"),partial.get("unknown_independence"))!=(None,None,None)
                    or partial.get("unavailable_count")!=1 or partial.get("coverage",{}).get("state")!="partial_unknown"
                    or len(partial.get("quotes",[]))!=4 or any(q["source"]["reference"]==a for q in partial.get("quotes",[]))):
                raise Failed("Exact cold damaged lineage failed: one input must be withheld; every aggregate stays unknown.")
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Evidence")
            ui.activate(process,window,keyboard,"Evidence origins and coverage")
            select_item("Saved case for evidence lineage",partial_case_position)
            def coverage_notice(name,expected):
                root=doc()
                if root is None:return None
                for node in ui.nodes(root):
                    if ui.label(node)!=name or not ui.has(node,api.STATE_VISIBLE):continue
                    if quote_words(node)==expected:return node
                    leaves=(quote_words(child) for child in ui.nodes(node) if child!=node and
                            child.getChildCount()==0 and ui.has(child,api.STATE_VISIBLE))
                    if " ".join(" ".join(leaves).split())==expected:return node
                return None
            active_case_label=partial_choices["cases"][partial_case_position-1]["name"] or "Unnamed case"
            try:
                ui.wait(process,lambda:coverage_notice("Selected lineage case",active_case_label),
                        "Cold partial lineage did not show its exact selected saved case.")
                ui.wait(process,lambda:coverage_notice("Coverage counts unknown","Coverage is partial. Some exact inputs are unavailable; counts are unknown."),
                        "Exact packaged partial lineage was available, but ordinary Evidence did not expose its unknown-count status.")
            except Failed:
                root=doc()
                # Only named-state booleans and role types, never source content.
                labels=("Saved case for evidence lineage","Evidence for this saved case","Partial evidence coverage",
                        "Selected lineage case","Coverage counts unknown")
                found={key:sorted({node.getRoleName() for node in ui.nodes(root)
                                   if ui.label(node)==key and ui.has(node,api.STATE_VISIBLE)}) for key in labels} if root else {}
                print("Cold partial lineage diagnostic: "+str(found),flush=True)
                raise
            ui.wait(process,lambda:coverage_notice("1 unavailable linked exact input","1 linked exact input is unavailable. No alternative was substituted."),
                    "Ordinary partial lineage did not expose the exact withheld-input count.")
            for label in ("Distinct origin count unknown","Revision count unknown","Unknown independence count unavailable"):
                ui.wait(process,lambda:coverage_notice(label,"Unknown"),"Ordinary partial lineage failed to withhold an aggregate.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after coverage fault failed.")
    finally:
        with sqlite3.connect(lineage_db) as fault:
            fault.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=?",
                          (b"Original independent A: 14 customer requests.\r\n",binding["product"],a.removesuffix("#text")))
    with owner(workspace,runtime) as send:
        recovered=send("read_evidence_lineage",{"binding":binding})
        if recovered.get("known_origins")!=2 or recovered.get("revision_count")!=5:
            raise Failed("Restoring original bytes did not recover exact lineage coverage.")
    if (workspace/"drafts-v1.sqlite3").read_bytes()!=exact_lineage_draft or approval_db.read_bytes()!=exact_lineage_approval:
        raise Failed("Recording lineage changed the saved decision or approval.")
    with closing(sqlite3.connect(lineage_evidence_path.as_uri()+"?mode=ro",uri=True)) as final_lineage_db:
        preserved=final_lineage_db.execute("SELECT * FROM evidence_revisions ORDER BY revision").fetchall()
        if any(row not in preserved for row in lineage_existing):
            raise Failed("Lineage changed or removed a previously retained evidence revision.")
    def lineage_metadata_rows():
        with closing(sqlite3.connect(lineage_evidence_path.as_uri()+"?mode=ro",uri=True)) as lineage_db:
            return tuple(tuple(lineage_db.execute("SELECT * FROM "+table+" ORDER BY 1,2,3,4,5").fetchall())
                         for table in ("local_lineage_pins","local_lineage_assertions","evidence_origins","evidence_assertion_links"))
    protected_lineage_rows=lineage_metadata_rows()
    if any(not rows for rows in protected_lineage_rows):
        raise Failed("Ordinary lineage did not persist its exact metadata rows.")
    print("PRODUCTBRAIN_ORDINARY_EVIDENCE_LINEAGE_PASS",flush=True)
    finish_baseline_phase("evidence-lineage")

    # Independent disposable retained measurement export, via the authenticated
    # ordinary owner. Only the source is supplied by setup; every observation
    # is entered, reviewed, retained and compared via the normal desktop UI.
    measurement_raw=(b"Pilot earlier: 20 of 100 eligible guests.\r\n"
                     b"Pilot later: 24 of 100 eligible guests.\r\n"
                     b"Pilot missing denominator: 24; denominator unavailable.\r\n"
                     b"Enterprise later: 24 of 100 eligible guests.\r\n")
    with owner(workspace,runtime) as send:
        measurement_scope={**{k:extended[k] for k in ("product","draft","revision","receipt")},"case_id":scope["case_id"]}
        measurement_ref=send("add_evidence",{"caption":"Reviewed measurement export.md",
            "bytes":b64encode(measurement_raw).decode("ascii"),"replaces":None})["reference"]
        if send("read_local_measurements",measurement_scope)!={"state":"local_measurements","rows":[]}:
            raise Failed("The independent ordinary measurement journal was not empty.")
    measurement_before=tuple(path.read_bytes() for path in history_paths)
    def open_measurements_from_evidence():
        ui.activate(process,window,keyboard,"Inspect evidence")
        ui.activate(process,window,keyboard,"Open a citation or attach a file")
        ui.fill(process,window,keyboard,"Citation",measurement_ref,authorized_values={"Citation":measurement_ref},required=True)
        ui.activate(process,window,keyboard,"Open citation")
        ui.activate(process,window,keyboard,"Compare with a saved case")
        ui.wait(process,lambda:text_node("Review saved case",{"heading"}),"Measurement source did not reach the saved-case review.")
        select_item("Saved case",1)
        ui.activate(process,window,keyboard,"Read case and citation")
        ui.wait(process,lambda:text_node("What the source says",{"heading"}),"Exact measurement source did not reopen.")
        ui.activate(process,window,keyboard,"Measurements")
        ui.wait(process,lambda:text_node("Measurements",{"heading"}),"The ordinary measurement context did not open.")
    def enter_measurement(label,cohort,numerator,denominator,start,end):
        ui.activate(process,window,keyboard,"Record observation")
        values={"Observation label":label,"Metric":"Guest comment rate","Metric definition":"Commenting guests / eligible invitees",
                "Cohort and eligibility":cohort,"Window start (UTC)":start,"Window end (UTC)":end,
                "Reporting time zone":"UTC","Reporting cadence":"7 days","Numerator":numerator}
        if denominator is not None: values["Denominator"]=denominator
        def named_control(label,roles):
            root=doc()
            matches=[]
            for node in ui.nodes(root) if root else ():
                if node.getRoleName() not in roles:
                    continue
                node.clearCache()
                if ui.label(node)==label and ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_SENSITIVE):
                    matches.append(node)
            return matches[0] if len(matches)==1 else None
        def named_focused(label,roles):
            node=named_control(label,roles)
            if node is not None:
                node.clearCache()
                if all(ui.has(node,state) for state in (api.STATE_FOCUSED,api.STATE_SHOWING)):
                    return node
            return None
        # Do not substitute the previously focused anonymous object. Require
        # the exact visible named control both before and after native typing.
        def verify_named_field(name,value):
            roles={"entry","text"}
            node=ui.tab_to(process,window,keyboard,lambda:named_control(name,roles),name,required=True)
            if named_focused(name,roles)!=node or ui.value(node):
                raise Failed("Fresh measurement field did not have exact named focus: "+name)
            keyboard.type(name,value,authorized_values={name:value})
            def complete():
                actual=named_focused(name,roles)
                if actual is not None and actual==node and ui.value(actual)==value:
                    return actual
                return None
            ui.wait(process,complete,"Measurement field lost its exact accessible name or value: "+name)
        for name,value in values.items():
            if name=="Window start (UTC)":
                ui.tab_to(process,window,keyboard,lambda:named_control("Unit",{"combo box","popup button"}),"Unit",required=True)
                if named_focused("Unit",{"combo box","popup button"}) is None:
                    raise Failed("The unit did not keep exact named focus.")
            if name=="Numerator":
                suppression=ui.tab_to(process,window,keyboard,lambda:named_control("Sample suppressed",{"check box"}),"Sample suppressed",required=True)
                if named_focused("Sample suppressed",{"check box"})!=suppression or ui.has(suppression,api.STATE_CHECKED):
                    raise Failed("Suppression did not expose its exact named unchecked state.")
            verify_named_field(name,value)
        ui.activate(process,window,keyboard,"Review observation")
        ui.wait(process,lambda:text_node("Review observation",{"heading"}),"The exact local measurement review did not open.")
        check_correction_text("Reviewed measurement passage",measurement_raw)
        ui.activate(process,window,keyboard,"Retain reviewed observation")
        ui.wait(process,lambda:ui.button(window,"Open source for "+label,enabled=True),"The reviewed observation was not retained by the ordinary UI.")
    def measurement_status(status):
        ui.wait(process,lambda:ui.has_status(window,status),"The actual comparison omitted its exact status.")
    def focused_button(label):
        node=ui.button(window,label,enabled=True)
        if node is not None:
            node.clearCache()
            if ui.has(node,api.STATE_FOCUSED):return node
        return None
    earlier_start="2026-12-01T00:00:00.000Z";later_start="2026-12-08T00:00:00.000Z";later_end="2026-12-15T00:00:00.000Z"
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_measurements_from_evidence()
        enter_measurement("Earlier pilot","Pilot guests","20","100",earlier_start,later_start)
        enter_measurement("Later pilot","Pilot guests","24","100",later_start,later_end)
        measurement_status("Observed change: +4 percentage points.")
        for caption in ("Earlier observation","Later observation"):
            def observation_selector(caption=caption):
                root=doc()
                nodes=[]
                for node in ui.nodes(root) if root else ():
                    if node.getRoleName() not in {"combo box","popup button"}:
                        continue
                    node.clearCache()
                    if ui.label(node)==caption and ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_SENSITIVE):
                        nodes.append(node)
                return nodes[0] if len(nodes)==1 else None
            selector=ui.tab_to(process,window,keyboard,observation_selector,caption,required=True)
            selector.clearCache()
            if observation_selector()!=selector or not all(ui.has(selector,state) for state in (api.STATE_FOCUSED,api.STATE_SHOWING)):
                raise Failed("Measurement comparison selector lost exact named focus: "+caption)
        def table_value(expected):
            root=doc()
            tables=[node for node in ui.nodes(root) if node.getRoleName()=="table" and ui.has(node,api.STATE_VISIBLE)] if root else []
            for table in tables:
                for node in ui.nodes(table):
                    if ui.has(node,api.STATE_VISIBLE) and (ui.label(node)==expected or quote_words(node)==expected):
                        return node
            return None
        for expected in ("20%","24%","100","Denominator"):
            ui.wait(process,lambda expected=expected:table_value(expected),"Accessible measurement table omitted "+expected+".")
        private_capture(capture_dir,keyboard,"ordinary-measurement-comparison")
        enter_measurement("Missing denominator","Pilot guests","24",None,later_start,later_end)
        measurement_status("Comparison unavailable. A denominator is missing.")
        if ui.has_status(window,"Observed change: +4 percentage points."):
            raise Failed("Missing denominator retained the prior delta.")
        enter_measurement("Enterprise later","Enterprise guests","24","100",later_start,later_end)
        measurement_status("Comparison unavailable. The eligible populations differ or are not recorded.")
        if ui.has_status(window,"Observed change: +4 percentage points."):
            raise Failed("Changed eligible population retained the prior delta.")
        ui.activate(process,window,keyboard,"Open source for Earlier pilot")
        check_correction_text("Original measurement wording",measurement_raw)
        keyboard.key("Escape")
        ui.wait(process,lambda:focused_button("Open source for Earlier pilot"),"Closing the exact measurement source lost its keyboard opener.")
        ui.activate(process,window,keyboard,"Close measurements")
        ui.wait(process,lambda:focused_button("Measurements"),"Closing measurements lost its keyboard opener.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after ordinary measurements failed.")
    with owner(workspace,runtime) as send:
        recorded=send("read_local_measurements",measurement_scope)
        if (recorded.get("state")!="local_measurements" or len(recorded.get("rows",[]))!=4 or
                [r["measurement"]["label"] for r in recorded["rows"]]!=["Enterprise later","Missing denominator","Later pilot","Earlier pilot"] or
                [r["measurement"]["denominator"] for r in recorded["rows"]]!=[100,None,100,100] or
                [r["measurement"]["cohort"] for r in recorded["rows"]]!=["Enterprise guests","Pilot guests","Pilot guests","Pilot guests"] or
                not all(r["comparison_allowed"] and r["citation"]["reference"]==measurement_ref for r in recorded["rows"])):
            raise Failed("Cold packaged owner lost the exact four independently reviewed observations.")
        exact=send("read_measurement_citation",{**measurement_scope,"observation_id":recorded["rows"][3]["id"]})
        if exact.get("quote")!=measurement_raw.decode("ascii"):
            raise Failed("Cold exact measurement citation did not preserve original CRLF bytes.")
        if send("read_local_measurements",{**measurement_scope,"case_id":"0"*32})!={"state":"unavailable"}:
            raise Failed("Measurement read crossed case scope.")
        from engine.python.workspace_ipc import LocalPeerError
        try:send("read_local_measurements",measurement_scope,authenticated=False)
        except (LocalPeerError,ConnectionError):pass
        else:raise Failed("Unauthenticated caller received the measurement inventory.")
    measurement_path=workspace/"local-measurements-v1.sqlite3"
    retained_measurement_bytes=measurement_path.read_bytes()
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_measurements_from_evidence()
        def earlier_control():
            hits=combos("Earlier observation")
            return hits[0] if len(hits)==1 else None
        def later_control():
            hits=combos("Later observation")
            return hits[0] if len(hits)==1 else None
        # Four rows are independently recovered by the packaged owner above.
        # Choose the oldest pilot and the second-newest valid pilot through
        # the actual named native selectors.
        ui.tab_to(process,window,keyboard,earlier_control,"Earlier observation",required=True)
        keyboard.key("End");keyboard.key("Tab")
        ui.tab_to(process,window,keyboard,later_control,"Later observation",required=True)
        keyboard.key("Down");keyboard.key("Down");keyboard.key("Tab")
        measurement_status("Observed change: +4 percentage points.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after cold ordinary measurement comparison failed.")
    if measurement_path.read_bytes()!=retained_measurement_bytes:
        raise Failed("Cold measurement comparison altered retained reviews.")
    if tuple(path.read_bytes() for path in history_paths)!=measurement_before:
        raise Failed("Recording observations altered draft, approval or evidence bytes.")
    if private_variants_path.read_bytes()!=private_variants_bytes:
        raise Failed("Later history and measurement work altered the private variants journal.")
    print("PRODUCTBRAIN_ORDINARY_LOCAL_MEASUREMENT_CONTEXT_PASS",flush=True)
    finish_baseline_phase("local-measurement-context")

    # Ordinary feature membership: independent accepted general and narrower
    # case, two exact conflicting reports, owner review via real packaged
    # authenticated transport, then actual normal Product experience.
    feature_cases=[{"id":uuid4().hex,"name":"General guest comments","condition":"Guest","outcome":"Guests may comment"},
                   {"id":uuid4().hex,"name":"Enterprise exception","condition":"Enterprise guest","outcome":"Enterprise approval is required"}]
    feature_raw=[b"General guest comment policy.\r\nExisting editor stays.\r\n",
                 b"Enterprise approval is required.\n",
                 b"Guest comment persisted in pilot.\r\n",
                 b"Guest comment did not persist in pilot.\n"]
    with owner(workspace,runtime) as send:
        prior_draft=send("read_draft",None)["record"]
        feature_body=deepcopy(prior_draft["body"]);feature_body["cases"].extend(feature_cases)
        if send("save_draft",{"revision":prior_draft["revision"],"body":feature_body}).get("state")!="saved":
            raise Failed("Could not save exact ordinary feature case identities.")
        feature_draft=send("read_draft",None)["record"]
        if (feature_draft["body"]["active_case"]!=prior_draft["body"]["active_case"] or
                feature_draft["body"]["cases"][:-2]!=prior_draft["body"]["cases"] or
                send("read_historical_decision",{**scope,"receipt":second["receipt"]})!=current_archive):
            raise Failed("Adding independent feature cases changed the original decision or historical receipt.")
        refs=[send("add_evidence",{"caption":caption,"bytes":b64encode(raw).decode("ascii"),"replaces":None})["reference"]
              for caption,raw in zip(("General guest.md","Enterprise rule.md","Pilot report A.md","Pilot report B.md"),feature_raw)]
        endpoints=[]
        for idx,case in enumerate(feature_cases):
            req={"product":feature_draft["product"],"case_id":case["id"],"draft":feature_draft["draft"],
                 "draft_revision":feature_draft["revision"],"draft_receipt":feature_draft["receipt"],
                 "locators":[{"reference":refs[idx],"start_line":None,"end_line":None}],
                 "metadata":{"conditions":[{"role":"guest"} if idx==0 else {"role":"guest","plan":"enterprise"}],
                 "outcome":case["outcome"],"protections":{"state":"recorded","items":["Existing editor stays."]} if idx==0 else {"state":"none","items":[]},
                 "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                 "effective_from":BASELINE_FROM,"effective_end":{"state":"open"}}}
            reviewed=send("prepare_baseline",req)
            if reviewed.get("state")!="review_required":raise Failed("Feature case exact preparation failed.")
            receipt=send("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":reviewed["review_digest"]})
            if receipt.get("state")!="recorded":raise Failed("Feature case explicit owner approval failed.")
            endpoints.append({"case_id":case["id"],"baseline_receipt":receipt["receipt"]})
        membership={"product":feature_draft["product"],"title":"Guest commenting feature",
          "general":endpoints[0],"exception":endpoints[1],
          "reports":[{"citation":{"reference":refs[idx],"start_line":1,"end_line":1},
                      "statement":wording,"cohort":["pilot-guests"],"start":"2020-01-01T00:00:00Z",
                      "end":"2020-01-02T00:00:00Z","predicate":"comment-persisted","unit":"boolean","polarity":idx==2}
                     for idx,wording in ((2,"Comment succeeded"),(3,"Comment failed"))]}
        feature_path=workspace/"local-features-v1.sqlite3"
        feature_before=tuple(path.read_bytes() for path in history_paths)
        prepared_feature=send("prepare_feature",membership)
        if (prepared_feature.get("state")!="review_required" or feature_path.exists() or
                prepared_feature["selection"]["comparison"].get("state")!="open_question"):
            raise Failed("Ordinary feature review did not preserve explicit conflict and pre-write boundary.")
        feature_receipt=send("approve_feature",{**membership,"choice":"approve_feature_membership",
              "attempt":uuid4().hex,"review_digest":prepared_feature["review_digest"]})
        if feature_receipt.get("state")!="recorded":raise Failed("Owner feature membership was not recorded.")
        feature_scope={"product":feature_draft["product"],"feature":feature_receipt["feature"],"receipt":feature_receipt["receipt"]}
        view=send("read_current_feature",feature_scope)
        if view.get("state")!="feature" or view.get("conflict",{}).get("policy_changed") is not False:
            raise Failed("Current ordinary feature projection did not preserve policy.")
        if tuple(path.read_bytes() for path in history_paths)!=feature_before:
            raise Failed("Feature membership changed already approved behavior or evidence.")
    feature_bytes=feature_path.read_bytes()
    def open_feature():
        ui.activate(process,window,keyboard,"Product")
        ui.activate(process,window,keyboard,"Open product features")
        ui.activate(process,window,keyboard,"Guest commenting feature")
        ui.wait(process,lambda:text_node("Guest commenting feature",{"heading"}),"Actual ordinary feature did not open.")
        for text in ("Guests may comment","Enterprise approval is required","Existing editor stays.","Comment succeeded","Comment failed",
                     "Reports are observations. They do not change accepted behavior."):
            require_text(text)
        def versions_disclosure():
            root=doc()
            return next((node for node in ui.nodes(root) if ui.label(node)=="Versions" and
                         ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)),None) if root else None
        ui.tab_to(process,window,keyboard,versions_disclosure,"Versions",required=True)
        keyboard.key("Return")
        for row_view in view["view"]["rows"]:
            if row_view["kind"]=="version":
                require_text(row_view["statement"])

    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_feature()
        for wording,raw in (("Comment succeeded",feature_raw[2]),("Comment failed",feature_raw[3])):
            opener="Open original source 1 for "+wording
            ui.activate(process,window,keyboard,opener)
            ui.wait(process,lambda:text_node("Original source",{"heading"}),"Exact feature source did not open.")
            def exact_source():
                root=doc()
                expected=raw.decode("utf-8").strip()
                regions=[node for node in ui.nodes(root) if ui.label(node)=="Exact original feature citation"
                         and ui.has(node,api.STATE_VISIBLE)] if root else []
                if len(regions)!=1:return None
                region=regions[0]
                leaves=(quote_words(node) for node in ui.nodes(region) if node!=region and
                        node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
                return region if expected in (quote_words(region)," ".join(" ".join(leaves).split())) else None
            ui.wait(process,exact_source,"Exact opposing report wording unavailable.")
            ui.activate(process,window,keyboard,"Back to feature")
            def source_focus():
                node=ui.button(window,opener,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):return node
                return None
            ui.wait(process,source_focus,"Feature source return lost its exact keyboard opener.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:raise Failed("Quit after ordinary feature review failed.")
    with owner(workspace,runtime) as send:
        cold=send("read_current_feature",feature_scope)
        if (cold.get("state")!="feature" or cold["view"]["rows"]!=view["view"]["rows"]
                or cold["report_locators"]!=view["report_locators"]):
            raise Failed("Cold feature receipt did not preserve exact accepted and observed rows.")
        for idx,proof in enumerate(cold["report_locators"]):
            passage=send("read_evidence",{"reference":proof["reference"],"start_line":proof["start_line"],"end_line":proof["end_line"]})
            if passage.get("passage",{}).get("bytes")!=b64encode(feature_raw[idx+2]).decode("ascii"):
                raise Failed("Cold opposing observation did not preserve exact original bytes.")
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Product")
        require_text("Two reviewed cases · Conflicting reports; policy unchanged.")
        summary_opener="Open feature: Guest commenting feature"
        ui.activate(process,window,keyboard,summary_opener)
        ui.wait(process,lambda:text_node("Guest commenting feature",{"heading"}),"Exact feature summary link did not open current receipt.")
        require_text("Comment succeeded")
        require_text("Enterprise approval is required")
        ui.activate(process,window,keyboard,"Back to Product summary")
        def summary_focus():
            node=ui.button(window,summary_opener,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):return node
            return None
        ui.wait(process,summary_focus,"Returning from exact feature did not restore Product summary keyboard focus.")
        require_text("Two reviewed cases · Conflicting reports; policy unchanged.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:raise Failed("Quit after cold feature reopen failed.")
    if feature_path.read_bytes()!=feature_bytes or tuple(path.read_bytes() for path in history_paths)!=feature_before:
        raise Failed("Ordinary feature open changed durable state.")
    if (measurement_path.read_bytes()!=retained_measurement_bytes or
            private_variants_path.read_bytes()!=private_variants_bytes):
        raise Failed("Independent feature membership changed measurement or private variant journal.")
    print("PRODUCTBRAIN_ORDINARY_FEATURE_MEMBERSHIP_PASS",flush=True)
    finish_baseline_phase("feature-membership")

    # Ordinary local retained-page qualification, not a connected external
    # provider. Only disposable chosen notes are seeded by the packaged owner.
    page_dir=cwd/"retained-pages"
    page_dir.mkdir(mode=0o700)
    for index in range(1,21):
        (page_dir/f"Retained page {index:02d}.txt").write_text(f"Exact kept source {index}.",encoding="utf-8")
    with owner(workspace,runtime) as send:
        pager_draft=send("read_draft",None)["record"]
        if pager_draft!=feature_draft:
            raise Failed("Retained pagination did not start from the exact post-feature draft.")
        preview=send("discover_preview",{"path":str(page_dir)})
        selected={"selection":preview["selection"]}
        count=0
        for _ in range(8):
            stage=send("discover_step",selected)
            for item in stage["files"]:
                params={**selected,"staged":item["staged"]}
                if not send("inspect_staged_source",{**params,"start_line":None,"end_line":None}).get("can_retain"):
                    raise Failed("Disposable retained page did not expose exact reviewed bytes.")
                if send("retain_staged_source",{**params,"choice":"keep_as_evidence"}).get("state")!="retained_evidence":
                    raise Failed("Explicit retained source did not record.")
                count+=1
            if stage["done"]:
                break
        if count!=20 or not stage["done"] or send("discover_discard",selected)!={"state":"discarded"}:
            raise Failed("Expected exactly twenty additional kept sources.")
        first_page=send("list_retained_sources",{"product":scope["product"],"cursor":None})
        if len(first_page.get("rows",[]))!=20 or not first_page.get("next"):
            raise Failed("Expected a genuine retained continuation.")
        oldest_page=send("list_retained_sources",{"product":scope["product"],"cursor":first_page["next"]})
        if ([item["reference"] for item in oldest_page.get("rows",[])]!=[retained["reference"]] or
                oldest_page.get("next") is not None or send("read_draft",None)["record"]!=pager_draft):
            raise Failed("Retained pages did not preserve original source or current draft.")
    first_caption=first_page["rows"][0]["caption"]
    evidence_file=workspace/"evidence-v1.sqlite3"
    hidden_file=workspace/"disposable-page-failure.sqlite3"
    page_bytes=tuple(path.read_bytes() for path in history_paths)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Evidence")
        ui.wait(process,lambda:ui.button(window,first_caption,enabled=True),"First-page source was not visible.")
        def checked_time():
            node=ui.button(window,first_caption,enabled=True)
            if node is None:
                return None
            parent=node.parent
            for _ in range(4):
                if parent is None or parent.getRoleName()=="list item":
                    break
                parent=parent.parent
            if parent is None:
                return None
            stamps=set()
            for item in ui.nodes(parent):
                item.clearCache()
                if not ui.has(item,api.STATE_VISIBLE):
                    continue
                values=[ui.label(item)]
                try:
                    values.append(ui.value(item).strip())
                except Unsupported:
                    pass
                for value in values:
                    match=re.fullmatch(r"(?:Source checked: )?(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z)",value)
                    if match:
                        stamps.add(match[1])
            return next(iter(stamps)) if len(stamps)==1 else None
        timestamp=ui.wait(process,checked_time,"First-page source had no exact verified check timestamp.")
        label_query="Title or exact citation"
        def exact_named_query():
            doc=ui.document(window)
            if doc is None: return None
            hits=[]
            for node in ui.nodes(doc):
                if node.getRoleName() not in {"entry","text"}: continue
                node.clearCache()
                if ui.label(node)==label_query and all(ui.has(node,state) for state in
                        (api.STATE_VISIBLE,api.STATE_EDITABLE,api.STATE_FOCUSABLE)):
                    hits.append(node)
            return hits[0] if len(hits)==1 else None
        def filter_value(expected,phase,original=None):
            def qualified():
                node=exact_named_query()
                if node is None or (original is not None and node!=original): return None
                node.clearCache()
                return node if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING) and ui.value(node)==expected else None
            try:
                return ui.wait(process,qualified,"Retained filter "+phase+": exact named focused query/value unavailable.")
            except Failed:
                doc=ui.document(window)
                candidates=[n for n in ui.nodes(doc) if n.getRoleName() in {"entry","text"}
                            and ui.has(n,api.STATE_VISIBLE) and ui.has(n,api.STATE_EDITABLE)] if doc else []
                print("Retained filter diagnostic: phase="+phase+
                      f"; visible editable roles={len(candidates)}; exact name={sum(ui.label(n)==label_query for n in candidates)};"
                      f" focused={sum(ui.has(n,api.STATE_FOCUSED) for n in candidates)}.",flush=True)
                raise
        def open_filter(expected,phase):
            print("Retained filter keyboard phase: "+phase,flush=True)
            def filter_button():
                candidate=ui.button(window,"Filter sources",enabled=True)
                if candidate is not None:
                    candidate.clearCache()
                    if ui.has(candidate,api.STATE_FOCUSABLE) and ui.has(candidate,api.STATE_VISIBLE):
                        return candidate
                return None
            def anchor():
                root=ui.document(window)
                if root is None:return None
                for item in ui.nodes(root):
                    item.clearCache()
                    if ui.has(item,api.STATE_FOCUSED) and ui.has(item,api.STATE_SHOWING) and ui.has(item,api.STATE_VISIBLE):
                        if (item.getRoleName()=="heading" and ui.label(item)=="Evidence") or ui.label(item) in ("Filter sources",first_caption):
                            return item
                return None
            ui.wait(process,anchor,"Retained filter "+phase+": genuine heading, exact row or filter opener focus unavailable.")
            ui.tab_to(process,window,keyboard,filter_button,"Filter sources",required=True)
            button=filter_button()
            if button is None or not ui.has(button,api.STATE_FOCUSED) or not ui.has(button,api.STATE_SHOWING):
                raise Failed("Retained filter did not receive exact showing keyboard focus.")
            keyboard.key("Return")
            return filter_value(expected,phase)
        def fill_filter(current,value,phase):
            # This requirement explicitly qualifies the stable native name;
            # same-live-control text with a lost name is not a passing result.
            if ui.value(current):
                keyboard.key("ctrl+a")
                keyboard.key("BackSpace")
            filter_value("",phase+" clear",current)
            if value:
                keyboard.type(label_query,value,authorized_values={label_query:value})
            filter_value(value,phase+" edit",current)
        def finish_filter(action,phase):
            ui.activate(process,window,keyboard,action)
            def returned():
                button=ui.button(window,"Filter sources",enabled=True)
                if button is not None: button.clearCache()
                return button if button is not None and ui.has(button,api.STATE_FOCUSED) and exact_named_query() is None else None
            ui.wait(process,returned,"Retained filter "+phase+": exact opener focus not restored.")
        query=open_filter("","initial")
        fill_filter(query,first_caption,"initial")
        finish_filter("Apply filters","apply")
        ui.wait(process,lambda:ui.button(window,first_caption,enabled=True),"Applying a title filter lost the exact source.")
        query=open_filter(first_caption,"reopen applied")
        fill_filter(query,"No such source","staged alternate")
        finish_filter("Cancel","cancel alternate")
        query=open_filter(first_caption,"reopen after cancel")
        finish_filter("Cancel","reopen cancel")
        # Fault injection is storage refusal to the actual ordinary reader,
        # not a mocked provider response, widget flag, or changed source bytes.
        import ctypes
        import stat
        expected_workspace=cwd.resolve()/"data"/"org.productbrain.desktop"/"workspace-v1"
        if (workspace!=expected_workspace or workspace.resolve(strict=True)!=expected_workspace or
                evidence_file.parent!=workspace or hidden_file.parent!=workspace):
            raise Failed("Disposable storage refusal requires the exact private test workspace.")
        # Linux renameat2 with RENAME_NOREPLACE atomically refuses any existing
        # destination. Never overwrite a new file on either fault or restore.
        libc=ctypes.CDLL(None,use_errno=True)
        try:
            rename_noreplace=libc.renameat2
        except AttributeError:
            raise Failed("Safe no-overwrite fault injection is unavailable.")
        rename_noreplace.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
        rename_noreplace.restype=ctypes.c_int
        directory=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        def private_identity(name):
            info=os.stat(name,dir_fd=directory,follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or
                    stat.S_IMODE(info.st_mode) not in (0o600,0o644)):
                raise Failed("The disposable evidence file is not an expected owned regular database.")
            return (info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_nlink,info.st_size,info.st_mtime_ns)
        def move_exact(source,destination,expected):
            if private_identity(source)!=expected:
                raise Failed("Disposable evidence identity changed; refusing to move either file.")
            if rename_noreplace(directory,os.fsencode(source),directory,os.fsencode(destination),1)!=0:
                raise Failed("Safe evidence move failed without replacing the destination; preserve both files.")
            if private_identity(destination)!=expected:
                raise Failed("Moved disposable evidence identity changed; preserving files for inspection.")
        try:
            directory_info=os.fstat(directory)
            named_info=workspace.lstat()
            if (not stat.S_ISDIR(directory_info.st_mode) or directory_info.st_uid!=os.geteuid() or
                    stat.S_IMODE(directory_info.st_mode)!=0o700 or
                    (directory_info.st_dev,directory_info.st_ino)!=(named_info.st_dev,named_info.st_ino)):
                raise Failed("Disposable evidence directory identity or mode is untrusted.")
            original_identity=private_identity(evidence_file.name)
            move_exact(evidence_file.name,hidden_file.name,original_identity)
            try:
                ui.activate(process,window,keyboard,"Load more kept sources")
                failure="The next kept source page could not be checked. Previous results retain their original check times; no new results were verified."
                ui.wait(process,lambda:ui.has_status(window,failure),"Second-page local storage refusal was not reported.")
                if checked_time()!=timestamp or ui.button(window,first_caption,enabled=True) is None:
                    raise Failed("Second-page refusal lost an exact previous result or its check timestamp.")
                if investigation_text("No evidence in this view yet.") or investigation_text("No matching sources."):
                    raise Failed("Second-page refusal was reported as empty success.")
            finally:
                move_exact(hidden_file.name,evidence_file.name,original_identity)
        finally:
            os.close(directory)
        ui.activate(process,window,keyboard,"Retry next kept source page")
        ui.wait(process,lambda:True if (ui.button(window,"Retry next kept source page") is None and
                    ui.button(window,"Load more kept sources") is None) else None,
                "Restored exact continuation did not finish.")
        if checked_time()!=timestamp:
            raise Failed("Retry changed the first page's original verified check timestamp.")
        def pagination_returned():
            root=ui.document(window)
            if root is None:return None
            for item in ui.nodes(root):
                item.clearCache()
                if item.getRoleName()=="heading" and ui.label(item)=="Evidence" and all(ui.has(item,state) for state in
                        (api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED)):
                    return item
            return None
        ui.wait(process,pagination_returned,"Terminal kept-source page did not return to the exact Evidence heading.")
        query=open_filter(first_caption,"after continuation retry")
        fill_filter(query,"","clear applied")
        finish_filter("Apply filters","clear applied")
        ui.activate(process,window,keyboard,"Discovery exercise.txt")
        opened_quote=ui.tab_to(process,window,keyboard,retained_quote,"Cited source text",required=True)
        expected_retained=" ".join(retained_raw.decode("utf-8").split())
        leaves=(quote_words(node) for node in ui.nodes(opened_quote) if node!=opened_quote and
                node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
        if quote_words(opened_quote)!=expected_retained and " ".join(" ".join(leaves).split())!=expected_retained:
            raise Failed("Retry opened a source other than the exact retained second page.")
        keyboard.key("Escape")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after retained-page recovery failed.")
    if (tuple(path.read_bytes() for path in history_paths)!=page_bytes or
            observation_path.read_bytes()!=observation_bytes or deferrals_path.read_bytes()!=old_deferrals or
            feature_path.read_bytes()!=feature_bytes or measurement_path.read_bytes()!=retained_measurement_bytes or
            private_variants_path.read_bytes()!=private_variants_bytes or lineage_metadata_rows()!=protected_lineage_rows):
        raise Failed("Retained pagination or refusal/retry altered durable source, lineage, draft or receipt.")
    print("PRODUCTBRAIN_ORDINARY_RETAINED_PAGE_REFUSAL_PASS",flush=True)
    finish_baseline_phase("retained-page-refusal")
    # Installed direct owner dependencies: actual independently approved hub
    # and peers, specific current line citations, visible reverse cycle,
    # bounded graph pages and ordered list parity. No fixture graph or grant.
    retained_context_paths=(measurement_path,private_variants_path,feature_path)
    retained_context_bytes=tuple(path.read_bytes() for path in retained_context_paths)
    relation_hub={"id":uuid4().hex,"name":"Commenting relationship hub","condition":"New guest","outcome":"Comment persists"}
    relation_peers=[{"id":uuid4().hex,"name":f"Related outcome {i+1:02}","condition":"New guest","outcome":f"Protect outcome {i+1:02}"}
                    for i in range(12)]
    relation_cases=[relation_hub,*relation_peers]
    relation_lines=[relation_peers[0]["name"]+" depends on "+relation_hub["name"]+".",
                    *(relation_hub["name"]+" depends on "+peer["name"]+"." for peer in relation_peers)]
    relation_raw=(chr(13)+chr(10)).join(relation_lines)+(chr(13)+chr(10))
    with owner(workspace,runtime) as send:
        original=send("read_draft",None)["record"]
        relation_body=deepcopy(original["body"]);relation_body["cases"].extend(relation_cases)
        if send("save_draft",{"revision":original["revision"],"body":relation_body}).get("state")!="saved":
            raise Failed("Could not save independent relationship cases.")
        relation_draft=send("read_draft",None)["record"]
        policy_raw=(chr(10).join(case["outcome"] for case in relation_cases)+chr(10)).encode("utf-8")
        policy_ref=send("add_evidence",{"caption":"Reviewed relationship case policy.md","bytes":b64encode(policy_raw).decode("ascii"),"replaces":None})["reference"]
        relation_ref=send("add_evidence",{"caption":"Reviewed directed dependencies.md","bytes":b64encode(relation_raw.encode()).decode("ascii"),"replaces":None})["reference"]
        endpoints=[]
        for index,case in enumerate(relation_cases):
            req={"product":relation_draft["product"],"case_id":case["id"],"draft":relation_draft["draft"],
                 "draft_revision":relation_draft["revision"],"draft_receipt":relation_draft["receipt"],
                 "locators":[{"reference":policy_ref,"start_line":index+1,"end_line":index+1}],
                 "metadata":{"conditions":[{"condition":"New guest"}],"outcome":case["outcome"],
                 "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                 "effective_from":BASELINE_FROM,"effective_end":{"state":"open"}}}
            prepared=send("prepare_baseline",req)
            if prepared.get("state")!="review_required":raise Failed("Relationship case exact preparation failed.")
            receipt=send("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":prepared["review_digest"]})
            if receipt.get("state")!="recorded":raise Failed("Relationship case owner approval failed.")
            endpoints.append({"case_id":case["id"],"baseline_receipt":receipt["receipt"]})
        relation_path=workspace/"local-relationships-v1.sqlite3"
        relation_before=tuple(path.read_bytes() for path in history_paths)
        actual_links=[]
        for index,line in enumerate(relation_lines):
            a,b=(endpoints[1],endpoints[0]) if index==0 else (endpoints[0],endpoints[index])
            req={"product":relation_draft["product"],"source":a,"target":b,"kind":"DEPENDS_ON","wording":line,
                 "citation":{"reference":relation_ref,"start_line":index+1,"end_line":index+1},
                 "effective_from":BASELINE_FROM,"effective_end":{"state":"open"}}
            prepared=send("prepare_relationship",req)
            if prepared.get("state")!="review_required" or (index==0 and relation_path.exists()):
                raise Failed("Relationship preview did not preserve pre-admission boundary.")
            receipt=send("approve_relationship",{**req,"choice":"approve_dependency","attempt":uuid4().hex,"review_digest":prepared["review_digest"]})
            if receipt.get("state")!="recorded":raise Failed("Explicit directed owner dependency was not recorded.")
            actual_links.append(receipt["receipt"])
        if tuple(path.read_bytes() for path in history_paths)!=relation_before:
            raise Failed("Dependency admission modified draft, approved cases, or evidence.")
        context=send("list_relationship_context",{"product":relation_draft["product"]})
        roots=context.get("cases",[])
        root_steps=next((index+1 for index,row in enumerate(roots) if row["case_id"]==relation_hub["id"]),None)
        if root_steps is None:raise Failed("Accepted hub was outside the ordinary bounded context.")
        graph_selector={"product":relation_draft["product"],**endpoints[0]}
        graph_view=send("prepare_relationship_view",graph_selector)
        if graph_view.get("state")!="relationship_view":raise Failed("Owner read did not open exact relationship view.")
        page_query={"scope":graph_view["scope"],"root":graph_view["root"],"cursor":None,"limit":4}
        pages=[send("read_relationship_page",page_query)]
        for _ in range(3):pages.append(send("read_relationship_page",{**page_query,"cursor":pages[-1]["next"]}))
        edges=[path["hops"][0] for page in pages for path in page["paths"]]
        if (len(edges)!=13 or len({edge["id"] for edge in edges})!=13 or set(edge["id"] for edge in edges)!=set(actual_links)
                or any(page.get("mode")!="direct_only" or any(len(path["hops"])!=1 for path in page["paths"]) for page in pages)
                or [len(page["paths"]) for page in pages]!=[4,4,4,1]
                or [page["omitted"] for page in pages]!=[9,5,1,0]
                or len({node["id"] for page in pages for node in page["nodes"]})!=13
                or [path["direction"] for path in pages[0]["paths"]][:2]!=["incoming","outgoing"]):
            raise Failed("Exact owner graph did not preserve bounded distinct cycle paths.")
        if send("read_relationship_page",{**page_query,"cursor":"4."+"a"*64})!={"state":"unavailable"}:
            raise Failed("Foreign continuation was not denied.")
    # Exact ordered labels come from the current authenticated owner pages,
    # not the accessibility tree being qualified. Each edge has two endpoint
    # controls (aria-pressed) and one exact citation action.
    relation_nodes={node["id"]:node["label"] for page in pages for node in page["nodes"]}
    expected_labels=tuple(label for edge in edges for label in
                          (relation_nodes[edge["from"]],relation_nodes[edge["to"]],"Read exact evidence"))
    expected_cycle=(relation_peers[0]["name"],relation_hub["name"],"Read exact evidence",
                    relation_hub["name"],relation_peers[0]["name"],"Read exact evidence")
    if expected_labels[:6]!=expected_cycle:
        raise Failed("Authenticated ordered relationship data omitted the explicit reverse cycle.")
    relation_bytes=relation_path.read_bytes()
    def graph_status(text):
        def exists():
            root=doc()
            if root is None:return None
            for node in ui.nodes(root):
                if not ui.has(node,api.STATE_VISIBLE):continue
                if ui.label(node)==text:return node
                if node.getRoleName() in {"status bar","paragraph","static","text","label"} and quote_words(node)==text:return node
            return None
        return ui.wait(process,exists,"Exact ordinary relationship count/truncation was not visible.")
    def ordered_relationship_list():
        root=doc()
        return ui.find(root,"Ordered relationship paths",{"list"}) if root else None
    def paths_labels():
        region=ordered_relationship_list()
        if region is None:return None
        labels=[]
        for node in ui.nodes(region):
            # WebKit may expose an aria-pressed endpoint as a toggle button.
            # Visibility, keyboard eligibility and exact owner-bound labels
            # are required regardless of which native button role is used.
            if node.getRoleName() not in {"push button","toggle button"}:continue
            node.clearCache()
            if all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):
                labels.append(ui.label(node))
        return tuple(labels)
    def wait_paths(expected,phase):
        def exact():
            observed=paths_labels()
            # ui.wait regards *any* non-None value as found. A partial/empty
            # rendered list is never a completed semantic graph.
            return observed if observed==expected else None
        try:
            return ui.wait(process,exact,"Exact ordered relationship paths unavailable: "+phase)
        except Failed:
            region=ordered_relationship_list()
            counts={"push button":0,"toggle button":0}
            if region is not None:
                for node in ui.nodes(region):
                    role=node.getRoleName()
                    if role in counts:
                        node.clearCache()
                        if all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):
                            counts[role]+=1
            actual=paths_labels()
            print("Relationship path diagnostic: phase="+phase+"; visible keyboard-eligible controls="+str(counts)+
                  "; expected="+str(len(expected))+"; observed="+str(len(actual) if actual is not None else None)+
                  "; exact-prefix="+str(actual is not None and actual==expected[:len(actual)])+
                  "; reverse-cycle="+str(actual is not None and actual[:6]==expected_cycle),flush=True)
            raise
    def first_path_citation():
        region=ordered_relationship_list()
        if region is None:return None
        # Exact first row, not any of the identically named citation buttons.
        for node in ui.nodes(region):
            if node.getRoleName() not in {"push button","toggle button"}:continue
            node.clearCache()
            if ui.label(node)=="Read exact evidence" and all(ui.has(node,state) for state in
                    (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):
                return node
        return None
    def first_path_citation_focused():
        node=first_path_citation()
        if node is not None:
            node.clearCache()
            if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
        return None
    def exact_relation_focus(label):
        def focused():
            node=ui.button(window,label,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):return node
            return None
        ui.wait(process,focused,"Relationship keyboard focus did not return to its exact opener.")
    def open_relation_graph():
        ui.activate(process,window,keyboard,"Product")
        ui.activate(process,window,keyboard,"Open product relationships")
        select_item("Accepted case to explore",root_steps)
        ui.activate(process,window,keyboard,"Explore relationships")
        ui.wait(process,lambda:text_node("Relationship paths",{"heading"}),"Ordinary relationship paths did not open.")
        graph_status("4 loaded paths · 4 loaded records · Incomplete view · 9 omitted from this page.")
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        open_relation_graph()
        initial_paths=wait_paths(expected_labels[:12],"initial explicit reverse cycle")
        require_text("Inferred paths are disabled. This view does not infer downstream impact.")
        def one_step_first_path():
            region=ordered_relationship_list()
            if region is None:return None
            headings=[node for node in ui.nodes(region) if node.getRoleName()=="heading"
                      and ui.has(node,api.STATE_VISIBLE)]
            if not headings:return None
            first=headings[0]
            leaves=(quote_words(node) for node in ui.nodes(first) if node!=first and
                    node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
            return first if "Path 1 · 1 step" in (quote_words(first)," ".join(" ".join(leaves).split())) else None
        ui.wait(process,one_step_first_path,"First visible relationship path was not one direct step.")
        if text_node("Original dependency evidence",{"heading"}) is not None:
            raise Failed("Original dependency evidence appeared before explicit disclosure.")
        ui.tab_to(process,window,keyboard,first_path_citation,"first relationship citation",required=True)
        ui.wait(process,first_path_citation_focused,"Keyboard did not target the exact first relationship citation.")
        keyboard.key("Return")
        ui.wait(process,lambda:text_node("Original dependency evidence",{"heading"}),"First original dependency citation did not open.")
        ui.wait(process,lambda:text_node("Reviewed directed dependencies.md",{"heading"}),"Original dependency source identity was not shown.")
        def first_original_quote():
            root=doc()
            regions=[node for node in ui.nodes(root) if ui.label(node)=="Exact original dependency citation"
                     and ui.has(node,api.STATE_VISIBLE)] if root else []
            if len(regions)!=1:return None
            region=regions[0]
            leaves=(quote_words(node) for node in ui.nodes(region) if node!=region and
                    node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE))
            # AT-SPI normalizes whitespace. The packaged cold evidence read
            # below separately compares the complete original CRLF bytes.
            return region if relation_lines[0] in (quote_words(region)," ".join(" ".join(leaves).split())) else None
        ui.wait(process,first_original_quote,"The first relationship citation did not show the exact original wording.")
        ui.tab_to(process,window,keyboard,lambda:ui.button(window,"Back to relationship paths",enabled=True),
                  "Back to relationship paths",required=True)
        keyboard.key("Return")
        ui.wait(process,first_path_citation_focused,"Citation return did not restore the exact first path button.")
        wait_paths(initial_paths,"return from exact citation")
        ui.activate(process,window,keyboard,"Show graph with paths")
        graph_status("Graph: 4 records · 4 directed connections.")
        wait_paths(initial_paths,"graph/list parity")
        for edges_count,node_count,omitted in ((8,8,5),(12,12,1)):
            ui.activate(process,window,keyboard,"Load more paths")
            graph_status(f"{edges_count} loaded paths · {node_count} loaded records · Incomplete view · {omitted} omitted from this page.")
            graph_status(f"Graph: {node_count} records · {edges_count} directed connections.")
            exact_relation_focus("Load more paths")
            expanded=wait_paths(expected_labels[:edges_count*3],f"exact expansion to {edges_count} paths")
            if expanded[:len(initial_paths)]!=initial_paths:
                raise Failed("Expanded graph lost or duplicated ordered path controls.")
        expanded_paths=wait_paths(expected_labels[:36],"final 12-path scope")
        ui.activate(process,window,keyboard,"Hide graph")
        exact_relation_focus("Show graph with paths")
        wait_paths(expanded_paths,"list parity after hiding graph")
        ui.activate(process,window,keyboard,"Back to previous view")
        exact_relation_focus("Explore relationships")
        ui.activate(process,window,keyboard,"Explore relationships")
        graph_status("4 loaded paths · 4 loaded records · Incomplete view · 9 omitted from this page.")
        wait_paths(initial_paths,"return to exact selected case")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:raise Failed("Quit after ordinary relationship exploration failed.")
    with owner(workspace,runtime) as send:
        cold_view=send("prepare_relationship_view",graph_selector)
        cold_page=send("read_relationship_page",{"scope":cold_view["scope"],"root":cold_view["root"],"cursor":None,"limit":4})
        if cold_page.get("paths")!=pages[0]["paths"]:raise Failed("Cold exact relationship receipts changed.")
        impact_scope={**{key:relation_draft[key] for key in ("product","draft","revision","receipt")},
                      "case_id":relation_hub["id"],"baseline_receipt":endpoints[0]["baseline_receipt"]}
        impact=send("read_product_impact",impact_scope)
        expected_receipts=[row["hops"][0]["id"] for row in cold_page["paths"]]
        if (impact.get("state")!="product_impact_basis" or impact.get("scope")!=impact_scope
                or impact.get("unaffected")!="not_established" or impact.get("link_coverage")!="bounded_partial"
                or [link["receipt"] for link in impact.get("direct_links",[])]!=expected_receipts):
            raise Failed("Cold impact review did not retain exact direct reviewed links and unknown effects.")
        if send("read_product_impact",{**impact_scope,"baseline_receipt":endpoints[1]["baseline_receipt"]})!={"state":"unavailable"}:
            raise Failed("Impact review accepted a different exact approved case receipt.")

        for edge in edges:
            query={"scope":cold_view["scope"],"root":cold_view["root"],"receipt":edge["id"]}
            pin=send("read_relationship_citation",query)
            if pin.get("state")!="relationship_citation":raise Failed("Cold relationship citation unavailable.")
            locator=pin["proof"]
            line_number=actual_links.index(edge["id"])+1
            if (locator["reference"],locator["start_line"],locator["end_line"])!=(relation_ref,line_number,line_number):
                raise Failed("Cold relationship receipt was not bound to its exact original source line.")
            passage=send("read_evidence",{"reference":locator["reference"],"start_line":locator["start_line"],"end_line":locator["end_line"]})
            exact=(relation_lines[line_number-1]+chr(13)+chr(10)).encode()
            if passage.get("passage",{}).get("bytes")!=b64encode(exact).decode("ascii"):
                raise Failed("Cold exact directed relationship bytes changed.")
    if relation_path.read_bytes()!=relation_bytes or tuple(path.read_bytes() for path in history_paths)!=relation_before or feature_path.read_bytes()!=feature_bytes:
        raise Failed("Ordinary graph read modified feature or approved product state.")
    with owner(workspace,runtime) as send:
        before_correction=send("prepare_relationship_view",graph_selector)
        old_query={"scope":before_correction["scope"],"root":before_correction["root"],"cursor":None,"limit":4}
        old_page=send("read_relationship_page",old_query)
        if old_page.get("state")!="relationship_page" or not old_page.get("next"):
            raise Failed("Current relation snapshot unavailable before explicit correction.")
        correction=send("add_evidence",{"caption":"Reviewed dependency correction.md",
             "bytes":b64encode(b"Review the recorded dependencies again.").decode("ascii"),"replaces":relation_ref})
        if correction.get("state")!="added":raise Failed("Explicit relationship source correction failed.")
        if send("read_relationship_page",{**old_query,"cursor":old_page["next"]})!={"state":"unavailable"}:
            raise Failed("Changed evidence allowed an old relationship continuation.")
        impact=send("read_product_impact",impact_scope)
        if (impact.get("state")!="product_impact_basis" or impact.get("direct_links")!=[]
                or impact.get("link_coverage")!="bounded_partial" or impact.get("unaffected")!="not_established"):
            raise Failed("Impact review exposed corrected relationship wording or invented a no-effect result.")
        updated=send("prepare_relationship_view",graph_selector)
        if updated.get("state")!="relationship_view":raise Failed("Could not reopen the same accepted root after correction.")
        withheld=send("read_relationship_page",{"scope":updated["scope"],"root":updated["root"],"cursor":None,"limit":4})
        if withheld.get("paths")!=[] or withheld.get("omitted")!=13 or not withheld.get("incomplete"):
            raise Failed("Corrected source did not withhold each affected dependency.")
    corrected_evidence=(workspace/"evidence-v1.sqlite3").read_bytes()
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        ui.activate(process,window,keyboard,"Product")
        ui.activate(process,window,keyboard,"Open product relationships")
        select_item("Accepted case to explore",root_steps)
        ui.activate(process,window,keyboard,"Explore relationships")
        graph_status("0 loaded paths · 1 loaded record · Incomplete view · 13 omitted from this page.")
        require_text("No paths are visible in this incomplete result.")
        if paths_labels() is not None:raise Failed("Corrected relationship view retained old ordered paths.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:raise Failed("Quit after corrected relationship view failed.")
    if (relation_path.read_bytes()!=relation_bytes or feature_path.read_bytes()!=feature_bytes or
            tuple(path.read_bytes() for path in history_paths[:2])!=relation_before[:2] or
            (workspace/"evidence-v1.sqlite3").read_bytes()!=corrected_evidence):
        raise Failed("Corrected relationship read damaged durable product or evidence records.")
    if tuple(path.read_bytes() for path in retained_context_paths)!=retained_context_bytes:
        raise Failed("Relationship exploration altered measurement, private variant, or feature journal bytes.")
    if lineage_metadata_rows()!=protected_lineage_rows:
        raise Failed("Relationship graph changed prior owner lineage metadata.")
    print("PRODUCTBRAIN_ORDINARY_RELATIONSHIP_GRAPH_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_PRODUCT_IMPACT_BASIS_PASS",flush=True)
    finish_baseline_phase("relationship-and-impact")

    # Final independent two-review contexts: one ordinary writer. Both prepare
    # calls and both confirmation clicks are actual UI actions, never injected
    # by the packaged owner helper. The owner helper only reads exact history.
    earlier_case="Earlier guest invitations"
    earlier_condition="Guest received an invitation before the policy changed."
    original_conditions=current_archive["conditions"]
    if original_conditions!=[{"condition":FIELDS["When"]}]:
        raise Failed("The source baseline did not retain the original new-invitation scope.")
    new_outcome="Earlier invitations may permit guest reactions without a paid editor seat."
    safeguard=second_protection+" Guest reactions must not create a paid editor seat."
    question_a="Earlier invitation exceptions are unresolved."
    question_b="Earlier invitation exceptions remain unresolved; review expired invitations separately."
    # Do not transfer a prior workspace's approved authority. Seed the
    # independent installed witness through its own authenticated ordinary
    # owner, which creates its own workspace-bound approval receipts.
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    parent_paths=(*history_paths,observation_path,deferrals_path,measurement_path,private_variants_path,feature_path,relation_path)
    parent_state=tuple(path.read_bytes() for path in parent_paths)
    parent_product=scope["product"]
    stale_profile=TemporaryDirectory(prefix="pbs-",dir=cwd.resolve().parent)
    stale_root=Path(stale_profile.name)
    stale_xdg={key:str(stale_root / leaf) for key,leaf in (
        ("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
        ("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
    for value in stale_xdg.values():
        Path(value).mkdir(mode=0o700)
    stale_workspace=Path(stale_xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
    stale_workspace.parent.mkdir(mode=0o700)
    stale_workspace.mkdir(mode=0o700)
    stale_runtime=Path(stale_xdg["XDG_RUNTIME_DIR"])/"productbrain"
    stale_runtime.mkdir(mode=0o700)
    if len(os.fsencode(stale_runtime / ("0"*32+".sock")))>107:
        raise Failed("Independent stale witness requires a shorter private runtime directory.")
    stale_env={**os.environ,**stale_xdg}
    stale_approval_db=stale_workspace/approval_db.name
    with owner(stale_workspace,stale_runtime) as send:
        initial=send("read_draft",None)["record"]
        case_id=initial["body"]["active_case"]
        if initial["product"]==parent_product or initial["revision"]!=0 or stale_approval_db.exists():
            raise Failed("Independent stale witness did not start as a fresh unapproved workspace.")
        scope={"product":initial["product"],"case_id":case_id}
        sibling={"id":uuid4().hex,"name":"Unreviewed editor","condition":"Other paid editor","outcome":"Retain access"}
        if send("read_baseline_history",scope)!={"state":"unavailable"}:
            raise Failed("New workspace inherited a product approval.")
        recorded=[]
        for index,outcome in enumerate((FIELDS["Expected outcome"], "Guests may comment on new invitations without a paid editor seat.")):
            case={"id":case_id,"name":FIELDS["Case name"],"condition":FIELDS["When"],"outcome":outcome}
            saved_seed=send("save_draft",{"revision":index,"body":{**initial["body"],"title":FIELDS["Decision title"],"cases":[case,sibling]}})
            if saved_seed.get("state")!="saved" or saved_seed.get("revision")!=index+1:
                raise Failed("Independent exact saved case was not created through its owner.")
            note=f"{outcome}\r\n{second_protection}\r\n".encode()
            source=send("add_evidence",{"caption":f"Independent policy {index+1}.txt",
                         "bytes":b64encode(note).decode("ascii"),"replaces":None})
            if source.get("state")!="added":
                raise Failed("Independent owner could not attach exact evidence.")
            reference=source["reference"]
            request={**scope,"draft":saved_seed["draft"],"draft_revision":saved_seed["revision"],
                     "draft_receipt":saved_seed["receipt"],
                     "locators":[{"reference":reference,"start_line":None,"end_line":None}],
                     "metadata":{"conditions":original_conditions,"outcome":outcome,
                        "protections":{"state":"recorded","items":[second_protection]},
                        "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                        "effective_from":BASELINE_FROM,"effective_end":{"state":"open"}}}
            review=send("prepare_baseline",request)
            if review.get("state")!="review_required":
                raise Failed("Independent ordinary owner did not prepare an explicit approval.")
            receipt=send("approve_baseline",{**request,"choice":"approve_selected",
                         "attempt":uuid4().hex,"review_digest":review["review_digest"]})
            if receipt.get("state")!="recorded":
                raise Failed("Independent ordinary owner did not commit an explicit approval.")
            recorded.append(receipt)
        first,second=recorded
        visible=first["receipt"]
        previous=send("read_historical_decision",{**scope,"receipt":visible})
        current_archive=send("read_historical_decision",{**scope,"receipt":second["receipt"]})
        extended=send("read_draft",None)["record"]
        cutoff=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
        active=send("read_baseline",{**scope,"recorded_at":cutoff,"effective_at":cutoff})
        if (active.get("state")!="accepted" or active.get("receipt")!=second["receipt"]
                or current_archive.get("conditions")!=original_conditions
                or active["selection"]["basis"]["pins"][0]["reference"]!=reference):
            raise Failed("Independent stale witness lacks its own still-applicable exact approval.")
    with launched(binary,stale_root,env=stale_env) as process:
        window,keyboard=enter(ui,process)
        # Earlier invitations are a different applicability condition, not
        # just outcome wording under the original new-invitation scope.
        for label,value in (("Case name",earlier_case),("When",earlier_condition),("Expected outcome",new_outcome)):
            ui.tab_to(process,window,keyboard,lambda:ui.field(window,label),label,required=True)
            keyboard.key("ctrl+a")
            keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,label,value,authorized_values={label:value},required=True)
        ui.activate(process,window,keyboard,"Save draft")
        ui.wait(process,lambda:ui.button(window,"Review saved case",enabled=True),"The changed earlier-invitation proposal was not saved.")
        open_review()
        ui.activate(process,window,keyboard,"Compare with approved baseline")
        require_text("Customer conditions differ or cannot be compared.")
        require_text(earlier_case)
        # Both conditions are concrete separate text/definition nodes, not
        # unlabelled generic blocks. No substring or alternate-scope fallback.
        try:
            require_text(FIELDS["When"])
            require_text(earlier_condition)
        except Failed:
            root=doc()
            region=ui.find(root,"Product Diff",{"landmark","panel","section","region"}) if root else None
            role_counts={}
            exact_roles={"original":set(),"proposed":set()}
            expected={"original":FIELDS["When"],"proposed":earlier_condition}
            for node in ui.nodes(region) if region is not None else ():
                node.clearCache()
                if not ui.has(node,api.STATE_VISIBLE):
                    continue
                role=node.getRoleName()
                role_counts[role]=role_counts.get(role,0)+1
                label=ui.label(node).strip()
                try:
                    value=ui.value(node).strip()
                except Unsupported:
                    value=""
                for key,condition in expected.items():
                    if condition in (label,value):
                        exact_roles[key].add(role)
            print("Condition accessibility diagnostic: "+
                  str({"diff_region_found":region is not None,"role_counts":role_counts,
                       "exact_roles":{key:sorted(roles) for key,roles in exact_roles.items()}}),
                  flush=True)
            raise
        require_text(new_outcome)
        keyboard.key("Escape")
        ui.activate(process,window,keyboard,"Prepare a baseline")
        def set_review_policy(question):
            for label,steps in (("What must stay true",1),("Who or what is excluded",2),("Unresolved questions",1)):
                select_item("What is recorded: "+label,steps)
            ui.owner_field_edit(process,window,keyboard,"What must stay true",safeguard,authorized_values={"What must stay true":safeguard})
            ui.owner_field_edit(process,window,keyboard,"Unresolved questions",question,authorized_values={"Unresolved questions":question})
            ui.fill(process,window,keyboard,"Applies from (UTC)",date,authorized_values={"Applies from (UTC)":date})
            select_item("Stops applying",2)
            ui.activate(process,window,keyboard,"Review approval")
            ui.wait(process,lambda:ui.button(window,"Approve this baseline",enabled=True),"Independent review did not prepare an exact digest.")
        set_review_policy(question_a)
        before_second=stale_approval_db.read_bytes()
        ui.activate(process,window,keyboard,"Set aside and open another review")
        ui.wait(process,lambda:text_node("Review 2 of 2",{"heading"}),"Independent second review did not open.")
        set_review_policy(question_b)
        if stale_approval_db.read_bytes()!=before_second:
            raise Failed("Preparing the independent policy review changed approval storage.")
        ui.activate(process,window,keyboard,"Approve this baseline")
        ui.wait(process,success,"Second explicit owner policy review did not record a receipt.")
        ui.activate(process,window,keyboard,"Show approval receipt")
        accepted_third=ui.wait(process,receipt_text,"Third exact receipt not visible.")
        if accepted_third in (visible,second["receipt"]):
            raise Failed("Independent policy review did not record a new exact receipt.")
        ui.activate(process,window,keyboard,"Hide approval receipt")
        after_second=stale_approval_db.read_bytes()
        ui.activate(process,window,keyboard,"Return to earlier review")
        ui.wait(process,lambda:text_node("Review 1 of 2",{"heading"}),"Earlier exact review did not return.")
        ui.activate(process,window,keyboard,"Approve this baseline")
        ui.wait(process,lambda:ui.has_status(window,"This exact draft or citation could not be rechecked. Return to review before approving."),
                "Stale earlier confirmation did not reject.")
        if stale_approval_db.read_bytes()!=after_second:
            raise Failed("Stale confirmation changed the approval journal.")
        ui.activate(process,window,keyboard,"Cancel baseline")
        ui.activate(process,window,keyboard,"Compare with approved baseline")
        require_text(safeguard)
        require_text(question_b)
        require_text("The draft keeps the recorded condition and outcome wording.")
        require_text(earlier_case)
        require_text(earlier_condition)
        require_text(new_outcome)
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after stale confirmation regression failed.")
    with owner(stale_workspace,stale_runtime) as send:
        refreshed=send("read_baseline_history",scope)
        if [record["receipt"] for record in refreshed["versions"]] != [accepted_third,second["receipt"],visible]:
            raise Failed("Stale confirmation created a receipt or changed historical order.")
        if (send("read_historical_decision",{**scope,"receipt":visible})!=previous or
                send("read_historical_decision",{**scope,"receipt":second["receipt"]})!=current_archive):
            raise Failed("A prior recorded policy was changed.")
        accepted=send("read_historical_decision",{**scope,"receipt":accepted_third})
        if (accepted.get("outcome")!=new_outcome or accepted.get("conditions")!=[{"condition":earlier_condition}] or
                accepted.get("protections")!={"state":"recorded","items":[safeguard]} or
                accepted.get("questions")!={"state":"recorded","items":[question_b]}):
            raise Failed("Refreshed recorded policy lost the exact earlier-invitation scope, safeguards or unresolved exceptions.")
        saved_earlier=send("read_draft",None)["record"]
        exact_case=next((case for case in saved_earlier["body"]["cases"] if case["id"]==scope["case_id"]),None)
        if exact_case!={"id":scope["case_id"],"name":earlier_case,"condition":earlier_condition,"outcome":new_outcome}:
            raise Failed("Earlier-invitation case identity or applicability was not saved exactly.")
        if next((case for case in saved_earlier["body"]["cases"] if case["id"]==sibling["id"]),None)!=sibling:
            raise Failed("The unrelated saved editor case changed.")
        cutoff=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
        active_earlier=send("read_baseline",{**scope,"recorded_at":cutoff,"effective_at":cutoff})
        if (active_earlier.get("state")!="accepted" or active_earlier.get("receipt")!=accepted_third or
                active_earlier["selection"]["basis"]["draft_case"]!={k:exact_case[k] for k in ("name","condition","outcome")} or
                active_earlier["selection"]["basis"]["pins"][0]["reference"]!=reference):
            raise Failed("The refreshed exact owner scope and cited approval did not match the ordinary earlier invitation review.")
    if stale_approval_db.read_bytes()!=after_second:
        raise Failed("Refresh after stale confirmation changed the approval journal.")
    stale_profile.cleanup()
    if tuple(path.read_bytes() for path in parent_paths)!=parent_state:
        raise Failed("Independent stale witness changed grouped workspace databases.")
    print("PRODUCTBRAIN_ORDINARY_STALE_PARALLEL_REVIEW_PASS",flush=True)
    finish_baseline_phase("stale-parallel-review")




    print("PRODUCTBRAIN_ORDINARY_CORRECTED_EVIDENCE_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_OVERVIEW_OWNER_PASS",flush=True)
    print("PASS: ordinary installed keyboard approval; accepted receipt and reviewed wording survived the draft edit.",flush=True)
    print("PRODUCTBRAIN_ORDINARY_DIFF_HISTORY_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_IMPLEMENTATION_PACKET_PASS",flush=True)
    if build_results and codex_executable is not None:
        print("PRODUCTBRAIN_ORDINARY_DIFF_HISTORY_CODEX_BUILD_PASS",flush=True)
        if os.environ.get("PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE")=="1":
            print("PRODUCTBRAIN_ORDINARY_IMPLEMENTATION_PACKET_CODEX_BUILD_PASS",flush=True)


def qualify_stable_case_edit(api,bus_error,binary,cwd,engine):
    """Ordinary single-field commit/cancel and presentation-only stable-ID history."""
    import json,sqlite3
    from base64 import b64encode
    from contextlib import closing
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from test_approval_owner_ipc import owner
    cwd=cwd.resolve(strict=True)
    profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd/"data" or
            engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or
            (profile/".productbrain-draft-smoke").exists() or os.geteuid()==0):
        raise Failed("Stable case edit requires the exact unmarked private hosted profile.")
    def snapshot(folder):
        return {path.name:path.read_bytes() for path in sorted(folder.glob("*.sqlite3"))}
    parent_before=snapshot(parent)
    with TemporaryDirectory(prefix="pbc-",dir=cwd.parent) as temporary:
        root=Path(temporary).resolve(strict=True)
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_DATA_HOME","data"),
             ("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Stable case edit socket path too long.")
        env={**os.environ,**xdg}
        raw=b"Guest can comment.\r\nNo new paid seat.\r\n"
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Stable case edit did not begin in a fresh workspace.")
            guest={"id":initial["body"]["active_case"],"name":"New guest","condition":"New invitation",
                   "outcome":"Guest may comment without adding a paid seat."}
            editor={"id":uuid4().hex,"name":"Paid editor","condition":"Existing paid editor","outcome":"Keep editing access."}
            body={"title":"Stable case edit","active_case":guest["id"],"cases":[guest,editor]}
            seeded=send("save_draft",{"revision":0,"body":body})
            if seeded.get("state")!="saved":raise Failed("Stable case edit did not seed the ordinary draft.")
            original=send("read_draft",None)["record"]
            if original["body"]!=body:raise Failed("Seeded stable identities differ.")
            ref=send("add_evidence",{"caption":"Disposable guest policy.md","bytes":b64encode(raw).decode(),"replaces":None})
            if ref.get("state")!="added":raise Failed("Stable case evidence unavailable.")
            request={"product":original["product"],"case_id":guest["id"],"draft":original["draft"],
                "draft_revision":original["revision"],"draft_receipt":original["receipt"],
                "locators":[{"reference":ref["reference"],"start_line":None,"end_line":None}],
                "metadata":{"conditions":[{"condition":guest["condition"]}],"outcome":guest["outcome"],
                    "protections":{"state":"recorded","items":["No new paid seat."]},"exclusions":{"state":"none","items":[]},
                    "questions":{"state":"unknown","items":[]},"effective_from":BASELINE_FROM,"effective_end":{"state":"open"}}}
            prepared=send("prepare_baseline",request)
            if prepared.get("state")!="review_required":raise Failed("Synthetic approved baseline preview unavailable.")
            approved=send("approve_baseline",{**request,"choice":"approve_selected","attempt":uuid4().hex,
                          "review_digest":prepared["review_digest"]})
            if approved.get("state")!="recorded":raise Failed("Synthetic independently scoped baseline unavailable.")
            archived_scope={"product":original["product"],"case_id":guest["id"],"receipt":approved["receipt"]}
            original_history=send("read_historical_decision",archived_scope)
            source_scope={"reference":ref["reference"],"start_line":None,"end_line":None}
            original_source=send("read_evidence",source_scope)
            if (original_history.get("state")!="historical_decision" or original_history.get("outcome")!=guest["outcome"]
                    or original_history.get("protections")!={"state":"recorded","items":["No new paid seat."]}
                    or original_source.get("passage",{}).get("bytes")!=b64encode(raw).decode("ascii")):
                raise Failed("The original exact approval and cited source could not be read.")
        protected={name:(workspace/name).read_bytes() for name in ("evidence-v1.sqlite3","local-approvals-v1.sqlite3")}
        db=workspace/"drafts-v1.sqlite3"
        def rows():
            with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,isolation_level=None,timeout=2)) as conn:
                conn.execute("PRAGMA query_only=ON")
                return conn.execute("SELECT revision,receipt,body FROM draft_revisions WHERE product=? AND draft=? ORDER BY revision",
                                    (original["product"],original["draft"])).fetchall()
        initial_rows=rows()
        def append_exact(before,expected,revision):
            after=rows()
            if (after[:-1]!=before or len(after)!=len(before)+1 or after[-1][0]!=revision
                    or after[-1][1]==before[-1][1] or json.loads(after[-1][2])!=expected):
                raise Failed("Stable case save modified prior revision or non-target case.")
            return after
        def authority_unchanged():
            if any((workspace/name).read_bytes()!=value for name,value in protected.items()):
                raise Failed("Ordinary draft edits mutated approved evidence.")
        ui=Desktop(api,bus_error)
        changed_outcome="Guest may comment and reply without adding a paid seat."
        changed={**guest,"outcome":changed_outcome}
        expected_changed={**body,"cases":[changed,editor]}
        renamed={**changed,"name":"Renamed new guest"}
        expected_renamed={**body,"cases":[renamed,editor]}
        expected_reordered={**body,"cases":[editor,renamed]}
        def replace(process,window,keyboard,label,value):
            ui.tab_to(process,window,keyboard,lambda:ui.field(window,label),label,required=True)
            keyboard.key("ctrl+a");keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,label,value,authorized_values={label:value},required=True)
        def button_focused(window,name):
            node=ui.button(window,name,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED):return node
            return None
        def activate_required(process,window,keyboard,label):
            # Same actual aria-pressed control as the previously qualified
            # baseline editor mode, not an arbitrary role or text fallback.
            locate=(lambda:ui.read_first_mode_button(window,label)) if label in {
                "Read-first view", "Use standard editor"} else (lambda:ui.button(window,label,enabled=True))
            ui.tab_to(process,window,keyboard,locate,label,required=True)
            keyboard.key("Return")
        def selector(window,label):
            document=ui.document(window)
            matches=[node for node in ui.nodes(document) if ui.label(node)==label and
                     node.getRoleName() in {"combo box","popup button"} and all(ui.has(node,state) for state in
                     (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if document else []
            return matches[0] if len(matches)==1 else None
        def compare(process,window,keyboard,index,older,latest,revision,changes,rename):
            activate_required(process,window,keyboard,"Review saved case")
            ui.tab_to(process,window,keyboard,lambda:selector(window,"Saved case"),"Saved case",required=True)
            for _ in range(index+1):keyboard.key("Down")
            keyboard.key("Tab")
            activate_required(process,window,keyboard,"Read previous saved draft")
            label=f"Saved draft revision {revision}"
            wording=f"{changes} recorded behavior wording {'change' if changes==1 else 'changes'} · Renames are not behavior changes."
            required={older["name"],latest["name"],older["condition"],latest["condition"],older["outcome"],latest["outcome"],wording}
            if changes:required.add("Wording differs")
            if rename:required.add("Renamed")
            def proof():
                document=ui.document(window)
                regions=[node for node in ui.nodes(document) if ui.label(node)==label and node.getRoleName() in
                         {"landmark","panel","section","region"} and ui.has(node,api.STATE_VISIBLE)] if document else []
                if len(regions)!=1:return None
                words=set()
                for node in ui.nodes(regions[0]):
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    words.add(ui.label(node).strip())
                    try:words.add(ui.value(node).strip())
                    except Unsupported:pass
                if (required<=words and ("Renamed" in words)==rename and ("Wording differs" in words)==bool(changes)):
                    return regions[0]
                return None
            ui.wait(process,proof,"Exact stable case history wording comparison differs.")
            activate_required(process,window,keyboard,"Hide previous saved draft")
            ui.wait(process,lambda:button_focused(window,"Read previous saved draft"),"Prior revision did not return to its opener.")
            keyboard.key("Escape")
            ui.wait(process,lambda:button_focused(window,"Review saved case"),"Review did not return to the draft.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            activate_required(process,window,keyboard,"Read-first view")
            activate_required(process,window,keyboard,"Edit expected outcome")
            replace(process,window,keyboard,"Expected outcome",changed_outcome)
            activate_required(process,window,keyboard,"Save draft")
            ui.wait(process,lambda:ui.has_status(window,"Draft saved · revision 2"),"Single-field save not confirmed.")
            changed_rows=append_exact(initial_rows,expected_changed,2)
            saved_draft_bytes=db.read_bytes()
            activate_required(process,window,keyboard,"Edit expected outcome")
            replace(process,window,keyboard,"Expected outcome","Discard this second outcome.")
            keyboard.key("Escape")
            ui.wait(process,lambda:button_focused(window,"Edit expected outcome"),"Cancelled second edit failed to restore its exact control.")
            ui.wait(process,lambda:ui.has_status(window,"Edit discarded."),"Second edit cancellation not confirmed.")
            if ui.button(window,"Save draft",enabled=True) is not None or rows()!=changed_rows or db.read_bytes()!=saved_draft_bytes:
                raise Failed("Cancellation left a dirty field or silently changed saved history.")
            authority_unchanged()
            activate_required(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after single edit failed.")
        with owner(workspace,runtime) as send:
            cold=send("read_draft",None)["record"]
            if cold["body"]!=expected_changed or cold["revision"]!=2 or cold["receipt"]!=changed_rows[-1][1]:
                raise Failed("Cold owner did not preserve the single saved outcome.")
        if db.read_bytes()!=saved_draft_bytes:raise Failed("Cold owner read changed the draft journal.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            outcome=ui.wait(process,lambda:ui.field(window,"Expected outcome"),"Cold exact outcome field unavailable.")
            if ui.value(outcome)!=changed_outcome:raise Failed("Cold installed editor restored a discarded second edit.")
            compare(process,window,keyboard,0,guest,changed,1,1,False)
            compare(process,window,keyboard,1,editor,editor,1,0,False)
            activate_required(process,window,keyboard,"Read-first view")
            activate_required(process,window,keyboard,"Edit case name")
            replace(process,window,keyboard,"Case name",renamed["name"])
            activate_required(process,window,keyboard,"Save draft")
            ui.wait(process,lambda:ui.has_status(window,"Draft saved · revision 3"),"Rename not explicitly saved.")
            renamed_rows=append_exact(changed_rows,expected_renamed,3)
            activate_required(process,window,keyboard,"Use standard editor")
            compare(process,window,keyboard,0,changed,renamed,2,0,True)
            activate_required(process,window,keyboard,"Read-first view")
            activate_required(process,window,keyboard,"Move case later")
            try:
                ui.wait(process,lambda:ui.read_first_case_selector(window,focused=True),
                        "Case reorder did not retain keyboard focus at stable case selector.")
            except Failed:
                print("Native stable case selector diagnostic: "+json.dumps(
                    ui.read_first_case_focus_diagnostic(window),sort_keys=True),flush=True)
                raise
            ui.wait(process,lambda:ui.has_status(window,"Unsaved edits"),"Reordering did not preserve an unsaved presentation.")
            if rows()!=renamed_rows:raise Failed("Case reorder implicitly persisted a change.")
            activate_required(process,window,keyboard,"Save draft")
            ui.wait(process,lambda:ui.has_status(window,"Draft saved · revision 4"),"Case reorder not explicitly saved.")
            reorder_rows=append_exact(renamed_rows,expected_reordered,4)
            activate_required(process,window,keyboard,"Use standard editor")
            compare(process,window,keyboard,0,editor,editor,3,0,False)
            compare(process,window,keyboard,1,renamed,renamed,3,0,False)
            authority_unchanged()
            activate_required(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after presentation edit failed.")
        with owner(workspace,runtime) as send:
            current=send("read_draft",None)["record"]
            if current["body"]!=expected_reordered or current["revision"]!=4 or current["receipt"]!=reorder_rows[-1][1]:
                raise Failed("Cold owner lost stable case order or exact selected identity.")
            scope={key:current[key] for key in ("product","draft","revision","receipt")}
            for row in (editor,renamed):
                previous=send("read_draft",{**scope,"mode":"previous_saved_case","case_id":row["id"]})
                if (previous.get("state")!="previous_saved_case" or previous["previous"]["case"]!=row or
                        previous["current"]["case"]!=row):
                    raise Failed("Cold same-ID previous case lookup manufactured a behavior change on reorder.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            for label,wording in (("Case name",renamed["name"]),("When",renamed["condition"]),("Expected outcome",renamed["outcome"])):
                node=ui.wait(process,lambda:ui.field(window,label),"Cold reordered field unavailable.")
                if ui.value(node)!=wording:raise Failed("Cold installed editor lost selected stable identity.")
            activate_required(process,window,keyboard,"Review saved case")
            ui.tab_to(process,window,keyboard,lambda:selector(window,"Saved case"),"Saved case",required=True)
            # Guest is now second, but the saved-case ID and approved receipt must not drift.
            for _ in range(2):keyboard.key("Down")
            keyboard.key("Tab")
            ui.fill(process,window,keyboard,"Exact citation",ref["reference"],
                    authorized_values={"Exact citation":ref["reference"]},required=True)
            activate_required(process,window,keyboard,"Read case and citation")
            activate_required(process,window,keyboard,"Approval history")
            activate_required(process,window,keyboard,"Show receipt for baseline 1")
            def region_words(label):
                doc=ui.document(window)
                hits=[node for node in ui.nodes(doc) if ui.label(node)==label and node.getRoleName() in
                      {"landmark","region","panel","section"} and ui.has(node,api.STATE_VISIBLE)] if doc else []
                if len(hits)!=1:return set()
                words=set()
                for node in ui.nodes(hits[0]):
                    node.clearCache()
                    if ui.has(node,api.STATE_VISIBLE):
                        words.add(ui.label(node).strip())
                        try:words.add(ui.value(node).strip())
                        except Unsupported:pass
                return words
            ui.wait(process,lambda:proof_or_pending(approved["receipt"] in region_words("Approval history")),
                    "Renamed and reordered case lost its archived approval receipt.")
            activate_required(process,window,keyboard,"Read decision for baseline 1")
            def historical_version():
                words=region_words("Recorded decision for baseline 1")
                return proof_or_pending({guest["outcome"],guest["condition"],"No new paid seat.",
                        "Historical decision. It does not establish what applies now."}<=words and changed_outcome not in words)
            ui.wait(process,historical_version,"Historical approval was substituted with edited draft wording.")
            opener="Inspect original citation 1 for baseline 1"
            activate_required(process,window,keyboard,opener)
            def check_original(label,expected):
                def locate():
                    doc=ui.document(window)
                    nodes=[node for node in ui.nodes(doc) if ui.label(node)==label and ui.has(node,api.STATE_VISIBLE)
                           and ui.has(node,api.STATE_FOCUSABLE)] if doc else []
                    return nodes[0] if len(nodes)==1 else None
                quote=ui.tab_to(process,window,keyboard,locate,label,required=True)
                def wording(node):
                    try:value=ui.value(node).strip()
                    except Unsupported:value=""
                    return " ".join((value or ui.label(node)).split())
                leaves=[wording(node) for node in ui.nodes(quote) if node!=quote and node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE)]
                if wording(quote)!=expected and " ".join(" ".join(leaves).split())!=expected:
                    raise Failed("Archived citation differs from exact retained original: "+label)
            check_original("Original citation reference",ref["reference"])
            check_original("Original cited text"," ".join(raw.decode("utf-8").split()))
            keyboard.key("Escape")
            ui.wait(process,lambda:button_focused(window,opener),"Archived citation did not return to its opener.")
            ui.wait(process,historical_version,"Archived decision vanished or drifted on return.")
            activate_required(process,window,keyboard,"Close approval history")
            activate_required(process,window,keyboard,"Return to draft")
            activate_required(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Final cold stable case quit failed.")
        with owner(workspace,runtime) as send:
            if send("read_historical_decision",archived_scope)!=original_history or send("read_evidence",source_scope)!=original_source:
                raise Failed("Historical receipt or exact original cited bytes changed after reopen.")
            if send("read_draft",None)["record"]!=current:raise Failed("Historic read mutated stable reordered draft.")
        if rows()!=reorder_rows:raise Failed("Cold draft reads wrote an extra revision.")
        authority_unchanged()
        def change_cold_disposable_head(proc):
            # Exactly one explicitly fixed owner edit in this witness' freshly
            # relocated workspace; no arbitrary paths, operations or payloads.
            base_record=current
            new_body=owner_body
            import json
            import socket,stat
            from engine.python.workspace_ipc import MAX_DESKTOP_FRAME, _pair_map, _read_frame, _require_peer, _send_frame
            # All directories are this function's own fresh TemporaryDirectory,
            # not an environment-selected product or any external recipient.
            if (fresh_root.parent!=cwd.parent or not fresh_root.name.startswith("pbd-") or
                    workspace!=fresh_root/"data"/"org.productbrain.desktop"/"workspace-v1" or
                    runtime!=fresh_root/"run"/"productbrain" or proc.poll() is not None):
                raise Failed("Cold draft owner path or process changed.")
            def identity(info):
                return (info.st_dev,info.st_ino,info.st_mode,info.st_uid,info.st_nlink,info.st_size)
            def private_directory(path):
                info=path.lstat()
                if (path.resolve(strict=True)!=path or not stat.S_ISDIR(info.st_mode) or
                        info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700):
                    raise Failed("Cold draft owner directory is not private.")
                return info
            workspace_info=private_directory(workspace)
            runtime_info=private_directory(runtime)
            record=workspace/".productbrain.owner.json"
            try:
                info=record.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or
                        stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or not 1<=info.st_size<=512):
                    raise Failed("Cold draft owner record is not private.")
                with os.fdopen(os.open(record,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC),"rb") as file:
                    if identity(os.fstat(file.fileno()))!=identity(info):
                        raise Failed("Cold draft owner record changed.")
                    payload=file.read(513)
                    if (len(payload)!=info.st_size or identity(os.fstat(file.fileno()))!=identity(info) or
                            identity(record.lstat())!=identity(info)):
                        raise Failed("Cold draft owner record changed during read.")
                peer=json.loads(payload.decode("utf-8"),object_pairs_hook=_pair_map)
                if (not isinstance(peer,dict) or set(peer)!={"workspace","incarnation","pid","desktop_key"} or
                        peer["workspace"]!=f"{workspace_info.st_dev:x}:{workspace_info.st_ino:x}" or
                        type(peer["pid"]) is not int or peer["pid"]<=1 or
                        any(not isinstance(peer[k],str) or not re.fullmatch(r"[0-9a-f]{32}",peer[k])
                            for k in ("incarnation","desktop_key"))):
                    raise Failed("Cold draft owner did not bind this exact workspace.")
                pid=peer["pid"]
                def proc_stat(number):
                    raw=(Path("/proc")/str(number)/"stat").read_text()
                    fields=raw[raw.rfind(")")+2:].split()
                    return int(fields[1]),fields[19]
                start=proc_stat(pid)[1]
                ancestor=pid
                for _ in range(4):
                    if ancestor==proc.pid:break
                    if ancestor<=1:raise Failed("Cold draft owner is not the launched app's descendant.")
                    ancestor=proc_stat(ancestor)[0]
                else:raise Failed("Cold draft owner ancestry unavailable.")
                if (Path("/proc")/str(pid)).stat().st_uid!=os.geteuid():
                    raise Failed("Cold draft owner UID differs.")
                endpoint=runtime/(peer["incarnation"]+".sock")
                socket_info=endpoint.lstat()
                if (not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid!=os.geteuid() or
                        stat.S_IMODE(socket_info.st_mode)!=0o600 or len(os.fsencode(endpoint))>107):
                    raise Failed("Cold draft owner endpoint is not exact and private.")
                nonce=uuid4().hex
                binding={"version":1,"workspace":peer["workspace"],"incarnation":peer["incarnation"],"nonce":nonce}
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                    conn.settimeout(5)
                    conn.connect(str(endpoint))
                    _require_peer(conn,pid=pid)
                    if (proc.poll() is not None or proc_stat(pid)[1]!=start or
                            identity(record.lstat())!=identity(info) or identity(endpoint.lstat())!=identity(socket_info) or
                            identity(private_directory(workspace))[:2]!=identity(workspace_info)[:2] or
                            identity(private_directory(runtime))[:2]!=identity(runtime_info)[:2]):
                        raise Failed("Cold draft owner changed before the single save.")
                    _send_frame(conn,{**binding,"operation":"save_draft","key":peer["desktop_key"],
                        "value":{"revision":base_record["revision"],"body":new_body}},MAX_DESKTOP_FRAME)
                    reply=_read_frame(conn,MAX_DESKTOP_FRAME)
                if (type(reply) is not dict or set(reply)!=(set(binding)|{"operation","value"}) or
                        type(reply["version"]) is not int or any(reply[k]!=v for k,v in binding.items()) or
                        reply["operation"]!="save_draft_result" or
                        proc.poll() is not None or proc_stat(pid)[1]!=start):
                    raise Failed("Cold draft owner save reply did not bind the same operation.")
                result=reply["value"]
                if (type(result) is not dict or set(result)!={"state","product","draft","revision","receipt"} or
                        result["state"]!="saved" or type(result["revision"]) is not int or
                        result["revision"]!=base_record["revision"]+1 or result["product"]!=base_record["product"] or
                        result["draft"]!=base_record["draft"] or
                        not re.fullmatch(r"[0-9a-f]{32}",result.get("receipt","")) or result["receipt"]==base_record["receipt"]):
                    raise Failed("Cold draft owner did not confirm its exact next draft revision.")
                return result["receipt"]
            except (OSError,ValueError,KeyError,TypeError,IndexError):
                # Never put the rendezvous token, frame, identifiers or raw
                # error content in a hosted log.
                raise Failed("Cold draft fixed owner save could not be qualified.") from None

        # The original app exited normally above. Relocate only the exact
        # workspace directory (not any HOME, WebKit or prior XDG browser
        # state) into a wholly fresh desktop profile.
        import stat
        origin_workspace=workspace
        origin_info=workspace.stat()
        original_draft_bytes=db.read_bytes()
        draft_before_conflict=rows()
        unsaved_outcome="Unsaved guest outcome in the reopened editor."
        owner_outcome="Another owner window saved this guest outcome."
        unsaved_body={**expected_reordered,"cases":[editor,{**renamed,"outcome":unsaved_outcome}]}
        owner_body={**expected_reordered,"cases":[editor,{**renamed,"outcome":owner_outcome}]}
        with TemporaryDirectory(prefix="pbd-",dir=cwd.parent) as fresh:
            fresh_root=Path(fresh).resolve(strict=True)
            fresh_xdg={key:str(fresh_root/leaf) for key,leaf in (("HOME","home"),("XDG_DATA_HOME","data"),
                 ("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),("XDG_STATE_HOME","state"),
                 ("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
            for value in fresh_xdg.values():Path(value).mkdir(mode=0o700)
            workspace=Path(fresh_xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
            workspace.parent.mkdir(mode=0o700)
            runtime=Path(fresh_xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
            if len(os.fsencode(runtime/("0"*32+".sock")))>107:
                raise Failed("Fresh cold draft runtime path is too long.")
            if (any(any(Path(fresh_xdg[key]).iterdir()) for key in ("HOME","XDG_CACHE_HOME","XDG_CONFIG_HOME","XDG_STATE_HOME","TMPDIR"))
                    or list(Path(fresh_xdg["XDG_DATA_HOME"]).iterdir())!=[workspace.parent]
                    or any(workspace.parent.iterdir()) or any(runtime.iterdir())):
                raise Failed("Fresh profile unexpectedly contains browser state.")
            origin_workspace.rename(workspace)
            db=workspace/"drafts-v1.sqlite3"
            relocated=workspace.stat()
            if (origin_workspace.exists() or (relocated.st_dev,relocated.st_ino)!=(origin_info.st_dev,origin_info.st_ino)
                    or not stat.S_ISDIR(relocated.st_mode) or db.read_bytes()!=original_draft_bytes
                    or rows()!=draft_before_conflict):
                raise Failed("Original draft was not relocated verbatim into a fresh profile.")
            authority_unchanged()
            fresh_env={**os.environ,**fresh_xdg}
            def exact_cold_fields(process,window,expected_outcome):
                for label,wording in (("Case name",renamed["name"]),("When",renamed["condition"]),("Expected outcome",expected_outcome)):
                    field=ui.wait(process,lambda:ui.field(window,label),"Fresh-profile exact case field missing.")
                    if ui.value(field)!=wording:raise Failed("Fresh profile did not reopen the original selected case.")
                def focused_name():
                    field=ui.field(window,"Case name")
                    if field is not None:
                        field.clearCache()
                        if ui.has(field,api.STATE_FOCUSED) and ui.value(field)==renamed["name"]:return field
                    return None
                ui.wait(process,focused_name,"Fresh profile did not focus the original selected case name.")
            with launched(binary,fresh_root,env=fresh_env) as process:
                window,keyboard=enter(ui,process)
                exact_cold_fields(process,window,renamed["outcome"])
                replace(process,window,keyboard,"Expected outcome",unsaved_outcome)
                ui.wait(process,lambda:ui.has_status(window,"Unsaved changes"),"Unsaved reopened draft buffer not indicated.")
                if rows()!=draft_before_conflict or db.read_bytes()!=original_draft_bytes:
                    raise Failed("Reopened working copy changed durable history before saving.")
                owner_receipt=change_cold_disposable_head(process)
                latest_rows=append_exact(draft_before_conflict,owner_body,current["revision"]+1)
                if latest_rows[-1][1]!=owner_receipt:raise Failed("Independent owner CAS receipt differs from journal.")
                committed_bytes=db.read_bytes()
                activate_required(process,window,keyboard,"Save draft")
                conflict=f"Another window saved revision {current['revision']+1}. Your unsaved edits are still here; copy them before reopening."
                ui.wait(process,lambda:ui.has_alert(window,conflict),"Reopened draft missing exact independent owner conflict.")
                ui.wait(process,lambda:ui.has_status(window,"Unsaved changes"),"Conflict did not separately preserve unsaved status.")
                field=ui.wait(process,lambda:ui.field(window,"Expected outcome"),"Conflict lost exact working outcome control.")
                if ui.value(field)!=unsaved_outcome:
                    raise Failed("Conflict overwrote unsaved reopened editor text.")
                activate_required(process,window,keyboard,"Show portable copy")
                copy=ui.wait(process,lambda:ui.field(window,"Portable copy"),"Conflict did not expose recoverable unsaved buffer.")
                if json.loads(ui.value(copy))!={"format":"productbrain-draft-copy-v1","based_on_revision":current["revision"],"body":unsaved_body}:
                    raise Failed("Conflict portable copy lost the original base revision or working text.")
                if rows()!=latest_rows or db.read_bytes()!=committed_bytes:
                    raise Failed("Stale reopened save appended, replaced or rewrote a durable revision.")
                authority_unchanged()
                activate_required(process,window,keyboard,"Quit")
                if process.wait(timeout=9)!=0:raise Failed("Quit after cold draft conflict failed.")
            with owner(workspace,runtime) as send:
                retained=send("read_draft",None)["record"]
                if (retained["product"]!=current["product"] or retained["draft"]!=current["draft"]
                        or retained["revision"]!=current["revision"]+1 or retained["receipt"]!=owner_receipt
                        or retained["body"]!=owner_body):
                    raise Failed("Cold owner did not read the independent exact accepted successor.")
                if send("read_historical_decision",archived_scope)!=original_history or send("read_evidence",source_scope)!=original_source:
                    raise Failed("Cold conflict changed prior approval or original cited evidence.")
            with launched(binary,fresh_root,env=fresh_env) as process:
                window,keyboard=enter(ui,process)
                exact_cold_fields(process,window,owner_outcome)
                if ui.has_alert(window,conflict) is not None or ui.has_status(window,"Unsaved changes") is not None:
                    raise Failed("New installed process restored an unsaved conflict as accepted draft state.")
                activate_required(process,window,keyboard,"Quit")
                if process.wait(timeout=9)!=0:raise Failed("Cold independent successor quit failed.")
            if rows()!=latest_rows or db.read_bytes()!=committed_bytes:
                raise Failed("Cold independent successor read changed durable draft history.")
            authority_unchanged()
    if snapshot(parent)!=parent_before:raise Failed("Independent stable case witness changed the parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_COLD_DRAFT_CONFLICT_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_STABLE_CASE_EDIT_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_STABLE_HISTORICAL_VERSION_PASS",flush=True)


def qualify_rename_recovery(api,bus_error,binary,cwd,engine):
    """Real native editor save denial/retry; no product failure injection hook."""
    import sqlite3,stat,json
    from tempfile import TemporaryDirectory
    from contextlib import closing
    from test_approval_owner_ipc import owner
    cwd=cwd.resolve(strict=True)
    profile=Path(os.environ["XDG_DATA_HOME"])
    runtime=Path(os.environ["XDG_RUNTIME_DIR"])/"productbrain"
    workspace=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd/"data"
            or runtime!=cwd/"run"/"productbrain" or (profile/".productbrain-draft-smoke").exists()
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or os.geteuid()==0):
        raise Failed("Rename recovery requires the existing unmarked non-root hosted disposable profile.")
    for directory in (cwd,profile,runtime,workspace):
        info=directory.lstat()
        if directory.resolve(strict=True)!=directory or info.st_uid!=os.geteuid() or not stat.S_ISDIR(info.st_mode):
            raise Failed("Rename recovery directories are not canonical and owned.")
    db=workspace/"drafts-v1.sqlite3"
    def identity():
        info=db.lstat()
        if db.resolve(strict=True)!=db or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1:
            raise Failed("Rename recovery database is not the exact owned private file.")
        return info.st_dev,info.st_ino
    original_identity=identity()
    with owner(workspace,runtime) as send:
        before=send("read_draft",None)["record"]
        if send("read_draft",{"mode":"latest_saved","product":before["product"],"draft":before["draft"]})!={"state":"draft","record":before}:
            raise Failed("Current draft adapter did not expose its scoped latest-saved read.")
    case_id=before["body"]["active_case"]
    index=next(i for i,case in enumerate(before["body"]["cases"]) if case["id"]==case_id)
    old=before["body"]["cases"][index]
    if not old["name"] or not old["condition"] or not old["outcome"]:
        raise Failed("Rename recovery needs a complete saved case.")
    title="Renamed guest case"
    outcome="Guests can comment, react, and view history."
    if title==old["name"] or outcome==old["outcome"]:
        raise Failed("Rename recovery needs distinct name and outcome.")
    expected=json.loads(json.dumps(before["body"]))
    expected["cases"][index].update(name=title,outcome=outcome)
    def rows():
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,isolation_level=None,timeout=2)) as conn:
            conn.execute("PRAGMA query_only=ON")
            return conn.execute("SELECT revision,receipt,body FROM draft_revisions WHERE product=? AND draft=? ORDER BY revision",
                                (before["product"],before["draft"])).fetchall()
    earlier=rows()
    db_bytes=db.read_bytes()
    if not earlier or earlier[-1][0]!=before["revision"] or earlier[-1][1]!=before["receipt"]:
        raise Failed("The exact earlier draft receipt is unavailable.")
    # What-if was already independently qualified on this original
    # workspace. A later ordinary rename must not edit its private journal.
    protected={name:(workspace/name).read_bytes() for name in ("evidence-v1.sqlite3","local-approvals-v1.sqlite3","local-private-variants-v1.sqlite3","local-measurements-v1.sqlite3","local-features-v1.sqlite3","local-relationships-v1.sqlite3")}
    ui=Desktop(api,bus_error)
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        def field(label):
            return ui.field(window,label)
        def replace(label,value):
            ui.tab_to(process,window,keyboard,lambda:field(label),label,required=True)
            keyboard.key("ctrl+a");keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,label,value,authorized_values={label:value},required=True)
        for label,value in (("Case name",old["name"]),("When",old["condition"]),("Expected outcome",old["outcome"])):
            ui.wait(process,lambda:True if field(label) is not None and ui.value(field(label))==value else None,
                    "The saved case did not reopen exactly.")
        replace("Case name",title)
        replace("Expected outcome",outcome)
        # A genuine independent SQLite writer lock on only the exact owned
        # disposable DB blocks BEGIN IMMEDIATE. It performs no row changes.
        if identity()!=original_identity:
            raise Failed("The disposable database changed identity before denial.")
        with closing(sqlite3.connect(db.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=2)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            try:
                ui.tab_to(process,window,keyboard,lambda:ui.button(window,"Save draft",enabled=True),"Save draft",required=True)
                keyboard.key("Return")
                def failed_save():
                    document=ui.document(window)
                    for node in ui.nodes(document) if document else ():
                        if ui.has(node,api.STATE_VISIBLE) and ui.label(node)=="Couldn’t save the draft. Your edits are still here.":
                            return node
                        if ui.has(node,api.STATE_VISIBLE):
                            try:
                                if ui.value(node).strip()=="Couldn’t save the draft. Your edits are still here.":
                                    return node
                            except Unsupported:
                                pass
                    return None
                ui.wait(process,failed_save,"SQLite denial did not surface an ordinary failed-save message.",seconds=16)
                if identity()!=original_identity or db.read_bytes()!=db_bytes or rows()!=earlier:
                    raise Failed("A denied save changed an earlier record or the database bytes.")
                if ui.value(field("Case name"))!=title or ui.value(field("Expected outcome"))!=outcome or ui.value(field("When"))!=old["condition"]:
                    raise Failed("The failed save discarded or changed the unsaved edits.")
                ui.activate(process,window,keyboard,"Show portable copy")
                copy=ui.wait(process,lambda:field("Portable copy"),"No accessible portable edit recovery copy.")
                if json.loads(ui.value(copy))!={"format":"productbrain-draft-copy-v1","based_on_revision":before["revision"],"body":expected}:
                    raise Failed("The recovery copy did not preserve exact unsaved edits and base revision.")
                expected_copy=ui.value(copy).encode("utf-8")
                home=Path(os.environ["HOME"]).resolve(strict=True)
                if home!=cwd/"home":raise Failed("Draft export requires the exact disposable home.")
                with TemporaryDirectory(prefix="Owner-draft-copy-",dir=home) as private:
                    folder=Path(private).resolve(strict=True)
                    def pick(*,cancel=False):
                        picker_title="Save unsaved draft copy"
                        def dialog():
                            apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
                            nodes=[node for app in apps for node in ui.nodes(app) if node.getRoleName() in {"file chooser","dialog","frame"}
                                   and ui.label(node)==picker_title and ui.has(node,api.STATE_VISIBLE)]
                            return nodes[0] if len(nodes)==1 else None
                        def instance():
                            try:
                                active=x11("getactivewindow")
                                if (not re.fullmatch(r"[1-9][0-9]*",active) or x11("getwindowpid",active)!=str(process.pid)
                                        or x11("getwindowname",active)!=picker_title or dialog() is None):return None
                                return DiscoveryPicker(process,active,folder,title=picker_title)
                            except Unsupported:return None
                        ui.activate(process,window,keyboard,"Save private draft copy")
                        picker=ui.wait(process,instance,"Exact owned unsaved copy picker unavailable.",unsupported=True)
                        picker.key("alt+Home")
                        def row(selected=False):
                            picker.check();return gtk_discovery_folder_row(ui,dialog(),home.name,folder.name,selected=selected)
                        def guard():
                            return row() is not None and picker.directory_identity(home)==picker.parent_identity and picker.directory_identity()==picker.root_identity
                        def bounds(node):return tuple(node.queryComponent().getExtents(api.DESKTOP_COORDS))
                        ui.wait(process,row,"Exact disposable draft copy folder unavailable.",unsupported=True)
                        picker.click_verified(row,guard,bounds)
                        ui.wait(process,lambda:row(True),"Exact draft copy folder not selected.")
                        if cancel:picker.key("Escape")
                        else:
                            def accept():
                                picker.check();return gtk_discovery_accept_button(ui,dialog(),label="Save private draft copy")
                            ui.wait(process,accept,"Exact draft copy confirmation unavailable.",unsupported=True)
                            picker.click_verified(accept,lambda:guard() and row(True) is not None,bounds)
                        ui.wait(process,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,"Draft copy picker did not return.")
                        keyboard.check()
                    pick(cancel=True)
                    ui.wait(process,lambda:ui.has_status(window,"No copy saved. Your unsaved text is still here."),"Draft copy cancellation unavailable.")
                    if list(folder.iterdir()):raise Failed("Cancelled draft copy wrote a file.")
                    pick()
                    ui.wait(process,lambda:ui.has_status(window,"Private draft copy saved. It is not an approved or saved product revision."),"Exact private copy not confirmed.")
                    exported=folder/"ProductBrain-unsaved-draft.json"
                    if (exported.read_bytes()!=expected_copy or stat.S_IMODE(exported.stat().st_mode)!=0o600 or exported.stat().st_nlink!=1
                            or list(folder.iterdir())!=[exported]):
                        raise Failed("Private draft export did not match exact unsaved buffer bytes.")
                    pick()
                    ui.wait(process,lambda:ui.has_status(window,"Copy was not confirmed. Check the destination or choose a different private folder. Existing files are not replaced."),"Duplicate copy refusal unavailable.")
                    if exported.read_bytes()!=expected_copy or list(folder.iterdir())!=[exported]:
                        raise Failed("Repeated copy replaced or added a private file.")
                    if identity()!=original_identity or db.read_bytes()!=db_bytes or rows()!=earlier:
                        raise Failed("Draft copy or editor blur changed the locked saved revision.")
                    if ui.value(field("Case name"))!=title or ui.value(field("Expected outcome"))!=outcome:
                        raise Failed("Draft copy changed the unsaved editor buffer.")
                    # Keep the actual exported buffer and exact closed prior
                    # draft bytes for the later installed predecessor adapter
                    # qualification. The active profile is never downgraded.
                    from smoke_linux_draft_adapter_revert import stage
                    from hashlib import file_digest
                    if any(os.path.lexists(str(db)+suffix) for suffix in ("-wal","-shm","-journal")):
                        raise Failed("The exported rollback base is not a sealed standalone draft database.")
                    with engine.open("rb") as packaged_engine:
                        engine_sha=file_digest(packaged_engine,"sha256").hexdigest()
                    stage(home,db_bytes,exported.read_bytes(),before,engine_sha)
                    print("PRODUCTBRAIN_ORDINARY_UNSAVED_DRAFT_FILE_PASS",flush=True)
            finally:
                lock.rollback()
        if identity()!=original_identity or db.read_bytes()!=db_bytes or rows()!=earlier:
            raise Failed("Releasing the denial changed saved history.")
        ui.activate(process,window,keyboard,"Hide portable copy")
        # Explicitly retry once after release, then read the earlier revision.
        ui.tab_to(process,window,keyboard,lambda:ui.button(window,"Save draft",enabled=True),"Save draft",required=True)
        keyboard.key("Return")
        ui.wait(process,lambda:ui.has_status(window,f"Saved locally · revision {before['revision']+1}"),
                "The explicit recovery save did not commit exactly one revision.")
        ui.activate(process,window,keyboard,"Review saved case")
        def selection():
            document=ui.document(window)
            matches=[node for node in ui.nodes(document) if ui.label(node)=="Saved case" and
                     node.getRoleName() in {"combo box","popup button"} and all(ui.has(node,state) for state in
                     (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if document else []
            return matches[0] if len(matches)==1 else None
        ui.tab_to(process,window,keyboard,selection,"Saved case",required=True)
        for _ in range(index+1):
            keyboard.key("Down")
        keyboard.key("Tab")
        opener="Read previous saved draft"
        ui.tab_to(process,window,keyboard,lambda:ui.button(window,opener,enabled=True),opener,required=True)
        keyboard.key("Return")
        def previous_scope():
            document=ui.document(window)
            label=f"Saved draft revision {before['revision']}"
            regions=[node for node in ui.nodes(document) if ui.label(node)==label and node.getRoleName() in
                     {"landmark","panel","section","region"} and ui.has(node,api.STATE_VISIBLE)] if document else []
            if len(regions)!=1:
                return None
            words=set()
            for node in ui.nodes(regions[0]):
                if not ui.has(node,api.STATE_VISIBLE): continue
                words.add(ui.label(node).strip())
                try: words.add(ui.value(node).strip())
                except Unsupported: pass
            required={old["name"],title,old["outcome"],outcome,old["condition"],"Renamed","Wording differs",
                      "1 recorded behavior wording change · Renames are not behavior changes."}
            return regions[0] if required<=words else None
        ui.wait(process,previous_scope,"The earlier exact case did not expose distinct rename and one behavior wording change.")
        ui.activate(process,window,keyboard,"Hide previous saved draft")
        def returned():
            node=ui.button(window,opener,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED): return node
            return None
        ui.wait(process,returned,"Hiding the earlier version did not return to its opener.")
        ui.activate(process,window,keyboard,"Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after rename recovery failed.")
    with owner(workspace,runtime) as send:
        after=send("read_draft",None)["record"]
        query={k:after[k] for k in ("product","draft","revision","receipt")}
        previous=send("read_draft",{**query,"case_id":case_id,"mode":"previous_saved_case"})
        if (after["revision"]!=before["revision"]+1 or after["receipt"]==before["receipt"]
                or after["body"]!=expected or previous.get("state")!="previous_saved_case"
                or previous["previous"]["case"]!=old or previous["current"]["case"]!=expected["cases"][index]):
            raise Failed("Cold recovery did not preserve a single exact same-ID edit and earlier case.")
    after_rows=rows()
    if (identity()!=original_identity or after_rows[:-1]!=earlier or len(after_rows)!=len(earlier)+1
            or after_rows[-1][1]!=after["receipt"] or json.loads(after_rows[-1][2])!=expected
            or any((workspace/name).read_bytes()!=raw for name,raw in protected.items())):
        raise Failed("Recovery changed earlier revision bytes or approval/evidence.")
    print("PRODUCTBRAIN_ORDINARY_RENAME_RECOVERY_PASS",flush=True)

    # Only after the independent rename proof and its immutable history check.
    # Reuse the latest retained correction; do not create an approval or alias
    # through the qualification harness. All choices are native owner actions.
    # Preserve the ordinary journals already qualified earlier in the same
    # profile even when this owner explicitly approves a rename.
    protected_related={name:(workspace/name).read_bytes() for name in
                       ("local-features-v1.sqlite3","local-measurements-v1.sqlite3",
                        "local-private-variants-v1.sqlite3","local-relationships-v1.sqlite3")}
    with owner(workspace,runtime) as send:
        alias_scope={**query,"case_id":case_id}
        correction=send("preview_diff_source_correction",alias_scope).get("source_correction",{})
        reference=correction.get("replacement",{}).get("reference")
        if not isinstance(reference,str) or not reference or correction.get("draft_receipt")!=after["receipt"]:
            raise Failed("Alias witness needs the exact current retained correction.")
        locator={"reference":reference,"start_line":None,"end_line":None}
        historic_scope={"product":after["product"],"case_id":case_id,
                        "receipt":correction.get("previous_receipt")}
        historic=send("read_historical_decision",historic_scope)
        if historic.get("state")!="historical_decision" or historic.get("receipt")!=historic_scope["receipt"]:
            raise Failed("The original corrected approval receipt is not independently readable.")
        if send("read_case_aliases",query)!={"state":"case_aliases","rows":[]}:
            raise Failed("A previous name association already exists.")
    alias_path=workspace/"case-search-aliases-v1.sqlite3"
    if alias_path.exists():
        raise Failed("The alias witness is not a fresh journal.")
    # Restrict named controls to unique visible editable/interactive targets;
    # never fall back to a previous anonymous input after typing.
    def exact(label,roles,*,focus=False):
        document=ui.document(window)
        found=[]
        for node in ui.nodes(document) if document else ():
            node.clearCache()
            if (ui.label(node)==label and node.getRoleName() in roles
                    and all(ui.has(node,st) for st in (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE))):
                found.append(node)
        if len(found)!=1:
            return None
        node=found[0]
        if focus and not all(ui.has(node,st) for st in (api.STATE_SHOWING,api.STATE_FOCUSED)):
            return None
        return node
    def tab_named(label,roles):
        ui.tab_to(process,window,keyboard,lambda:exact(label,roles),label,required=True)
        return ui.wait(process,lambda:exact(label,roles,focus=True),
                       f"The exact {label} control was not focused and showing.")
    def press(label,roles={"push button"}):
        tab_named(label,roles)
        keyboard.key("Return")
    def text_input(label,value,*,replace=False):
        roles={"entry","text","combo box"}
        prior=tab_named(label,roles)
        if replace:
            keyboard.key("ctrl+a");keyboard.key("BackSpace")
        if ui.value(prior):
            raise Failed(f"Expected an empty exact {label} control.")
        keyboard.type(label,value,authorized_values={label:value})
        ui.wait(process,lambda:True if exact(label,roles,focus=True)==prior and ui.value(prior)==value else None,
                f"The exact named {label} did not retain its keyboard-edited text.")
    def choose(label,steps):
        tab_named(label,{"combo box","popup button"})
        for _ in range(steps): keyboard.key("Down")
        keyboard.key("Tab")
    def visible_literal(label,roles=None,*,within=None):
        document=within() if within else ui.document(window)
        for node in ui.nodes(document) if document else ():
            node.clearCache()
            if not ui.has(node,api.STATE_VISIBLE) or (roles is not None and node.getRoleName() not in roles):
                continue
            if ui.label(node).strip()==label:
                return node
            try:
                if ui.value(node).strip()==label:return node
            except Unsupported:pass
        return None
    def require_literal(label,roles=None,*,step,within=None):
        # The step is an explicitly selected nonsensitive constant, never
        # case wording, a citation, a receipt or a query. Keep diagnostics
        # meaningful while avoiding private identifiers in hosted logs.
        try:
            return ui.wait(process,lambda:visible_literal(label,roles,within=within),
                           "Ordinary alias witness: "+step+" exact visible text absent.")
        except Failed as error:
            root=within() if within else ui.document(window)
            counts={}
            for node in ui.nodes(root) if root else ():
                if ui.has(node,api.STATE_VISIBLE):
                    role=node.getRoleName()
                    if roles is None or role in roles:counts[role]=counts.get(role,0)+1
            raise Failed(f"{error} Visible candidate role counts: {counts}.") from error
    def review(phase):
        press("Review saved case")
        choose("Saved case",index+1)
        text_input("Exact citation",reference)
        press("Read case and citation")
        require_literal("What the source says",{"heading"},step=phase+": reviewed source heading")
    reason="Recognize the previous saved label"
    withdrawal="Withdraw the previous search label"
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        print("Ordinary alias witness phase: retain",flush=True)
        review("retain")
        press("Review previous case name")
        text_input("Alias review reason",reason)
        press("Review previous name")
        require_literal("Review unavailable. A distinct previous saved name and an exact current approved citation are required.",step="unapproved alias denied")
        if alias_path.exists():
            raise Failed("An unapproved alias review created a journal.")
        press("Close previous name")
        press("Prepare a baseline")
        # Ordinary approval controls already independently qualified; this
        # approval is deliberately for the newly renamed exact draft revision.
        for label,steps in (("What must stay true",1),("Who or what is excluded",2),("Unresolved questions",3)):
            choose("What is recorded: "+label,steps)
        protection="Existing paid editors keep access."
        ui.fill(process,window,keyboard,"What must stay true",protection,
                authorized_values={"What must stay true":protection},required=True)
        date=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        ui.fill(process,window,keyboard,"Applies from (UTC)",date,
                authorized_values={"Applies from (UTC)":date},required=True)
        choose("Stops applying",2)
        press("Review approval")
        press("Approve this baseline")
        require_literal("Baseline approved",{"heading"},step="renamed baseline approved")
        press("Show approval receipt")
        def approved_receipt():
            document=ui.document(window)
            found=set()
            for node in ui.nodes(document) if document else ():
                if not ui.has(node,api.STATE_VISIBLE) or node.getRoleName() not in {"paragraph","static","text","label"}:
                    continue
                value=ui.label(node).strip()
                if not value:
                    try:value=ui.value(node).strip()
                    except Unsupported:continue
                if re.fullmatch(r"[0-9a-f]{32}",value):found.add(value)
            return next(iter(found)) if len(found)==1 else None
        displayed_approval=ui.wait(process,approved_receipt,"New exact owner approval receipt missing.")
        press("Hide approval receipt")
        press("Back to comparison")
        protected_alias={name:(workspace/name).read_bytes() for name in
                         ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3")}
        press("Review previous case name")
        text_input("Alias review reason",reason)
        press("Review previous name")
        require_literal("Previous name: "+old["name"],step="review previous name")
        require_literal("Current saved case: "+title,step="review current name")
        require_literal("Review reason: "+reason,step="review exact reason")
        # An explicit named disclosure button works independently of WebKit's
        # varying native summary/disclosure mapping. Require real keyboard
        # focus and the complete exact visible reference region before retain.
        def exact_alias_references():
            document=ui.document(window)
            regions=[node for node in ui.nodes(document) if ui.label(node)=="Exact alias references"
                     and node.getRoleName() in {"landmark","panel","section","region"}
                     and ui.has(node,api.STATE_VISIBLE)] if document else []
            if len(regions)!=1:return None
            words=set()
            for node in ui.nodes(regions[0]):
                if not ui.has(node,api.STATE_VISIBLE):continue
                words.add(ui.label(node).strip())
                try:words.add(ui.value(node).strip())
                except Unsupported:pass
            required={"Earlier saved receipt: "+before["receipt"],
                      "Current approved receipt: "+displayed_approval,
                      "Exact citation: "+reference+" · Whole source"}
            return regions[0] if required<=words else None
        if exact_alias_references() is not None or visible_literal("Earlier saved receipt: "+before["receipt"]) is not None:
            raise Failed("Exact alias references appeared before keyboard disclosure.")
        reference_roles={"push button","toggle button"}
        press("Review exact references",reference_roles)
        ui.wait(process,exact_alias_references,"Exact alias reference region did not show all reviewed receipts and citation.")
        ui.wait(process,lambda:exact("Review exact references",reference_roles,focus=True),
                "Opening exact alias references lost keyboard focus.")
        press("Retain reviewed alias")
        require_literal("Search alias: "+old["name"],step="retained exact alias visible")
        press("Close previous name")
        press("Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after retaining ordinary alias failed.")
    with owner(workspace,runtime) as send:
        stamp=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")
        current=send("read_baseline",{"product":after["product"],"case_id":case_id,"recorded_at":stamp,"effective_at":stamp})
        aliases=send("read_case_aliases",query)
        basis=current.get("selection",{}).get("basis",{})
        pins=[{k:pin[k] for k in locator} for pin in basis.get("pins",[])]
        matches=aliases.get("rows",[])
        indexed=send("read_case_aliases",{**query,"query":old["name"].upper()})
        if indexed!={"state":"case_alias_matches","rows":matches,"ambiguous":False}:
            raise Failed("The current indexed normalized alias did not match the exact cold inventory.")
        if (current.get("state")!="accepted" or current.get("receipt")!=displayed_approval or basis.get("draft_receipt")!=after["receipt"]
                or locator not in pins or len(matches)!=1 or matches[0].get("case_id")!=case_id
                or matches[0].get("alias")!=old["name"] or matches[0].get("current_name")!=title
                or send("read_draft",None)["record"]!=after):
            raise Failed("Cold owner did not recover the exact retained alias and current cited approval.")
    if any((workspace/name).read_bytes()!=raw for name,raw in protected_alias.items()):
        raise Failed("Recording the search-only association changed draft, evidence or approval bytes.")
    hit=title+" · Saved draft case · Former name"
    def search_dialog():
        document=ui.document(window)
        dialogs=[node for node in ui.nodes(document) if node.getRoleName()=="dialog"
                 and ui.label(node)=="Find in ProductBrain" and ui.has(node,api.STATE_VISIBLE)] if document else []
        return dialogs[0] if len(dialogs)==1 else None
    def open_search(phase):
        press("Search",{"push button","combo box"})
        require_literal("Find in ProductBrain",{"dialog"},step=phase+": search dialog")
        # Explicitly choose the accessible ordinary standard form to select by
        # keyboard and avoid platform-specific active-descendant behavior.
        if exact("Use standard search form",{"push button"}) is not None:
            press("Use standard search form")
        text_input("Search by name or ID",old["name"],replace=True)
        keyboard.key("Return")
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        print("Ordinary alias witness phase: search and withdraw",flush=True)
        open_search("active alias")
        ui.wait(process,lambda:exact(hit,{"push button"}),"Named former-name result missing.")
        if visible_literal(title,{"heading"}) is not None or exact("Back to results",{"push button"}) is not None:
            raise Failed("Searching a prior label automatically opened a saved case.")
        press(hit)
        require_literal(title,{"heading"},step="selected former-name result",within=search_dialog)
        press("Back to results")
        field=ui.wait(process,lambda:exact("Search by name or ID",{"entry","text"}),"Back lost the named search query.")
        if ui.value(field)!=old["name"]:
            raise Failed("Back changed the exact selected query.")
        ui.wait(process,lambda:exact(hit,{"push button"},focus=True),"Back did not return focus to the exact result.")
        keyboard.key("Escape")
        review("withdrawal")
        press("Review previous case name")
        require_literal("Search alias: "+old["name"],step="withdrawal reopened exact alias")
        text_input("Alias review reason",withdrawal)
        press("Review withdrawal")
        require_literal("Review reason: "+withdrawal,step="review exact withdrawal reason")
        press("Withdraw reviewed alias")
        ui.wait(process,lambda:ui.button(window,"Review previous name"),"The confirmed withdrawal did not close the active association.")
        if visible_literal("Search alias: "+old["name"]) is not None:
            raise Failed("The withdrawn alias remained visible.")
        press("Close previous name")
        press("Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after withdrawing ordinary alias failed.")
    with owner(workspace,runtime) as send:
        if (send("read_case_aliases",query)!={"state":"case_aliases","rows":[]}
                or send("read_case_aliases",{**query,"query":old["name"].upper()})!={"state":"case_alias_matches","rows":[],"ambiguous":False}):
            raise Failed("Cold owner retained withdrawn search authority.")
        if send("read_historical_decision",historic_scope)!=historic:
            raise Failed("The explicitly approved rename or alias modified the earlier historical receipt.")
        # Command search intentionally uses the bounded retained-source
        # catalogue. This native profile already proved a real retained
        # continuation earlier. Derive the exact expected status from the
        # current packaged owner, not from a fixture or a blanket OR.
        product=after["product"]
        retained=send("list_retained_sources",{"product":product})
        page=send("list_retained_sources",{"product":product,"cursor":None})
        if (retained.get("state")!="retained_sources" or retained.get("product")!=product
                or type(retained.get("partial")) is not bool
                or page.get("state")!="retained_sources_page" or page.get("product")!=product
                or retained.get("rows")!=page.get("rows") or len(page.get("rows",[]))!=20
                or not page.get("next") or retained["partial"] is not True):
            raise Failed("Cold alias profile lost its independently verified retained continuation.")
        continuation=send("list_retained_sources",{"product":product,"cursor":page["next"]})
        if (continuation.get("state")!="retained_sources_page" or continuation.get("product")!=product
                or not continuation.get("rows") or
                {row["reference"] for row in page["rows"]}&{row["reference"] for row in continuation["rows"]}):
            raise Failed("Cold alias retained continuation was unavailable or overlapped.")
        if send("read_draft",None)["record"]!=after:
            raise Failed("Cold alias source coverage check changed the saved scope.")
        # Match the product search's ASCII synthetic name/token semantics
        # against the exact inspected catalogue and all current saved names.
        # No result may be hidden merely to satisfy the empty status check.
        if continuation.get("next") is not None:
            raise Failed("Unexpected additional retained continuation in this disposable profile.")
        candidates=[after["body"]["title"],*(row["name"] for row in after["body"]["cases"]),
                    *(row["caption"] for row in (*page["rows"],*continuation["rows"]))]
        if not old["name"].isascii() or not all(isinstance(value,str) and value.isascii() for value in candidates):
            raise Failed("Cold search witness requires its original synthetic ASCII labels.")
        terms=set(re.findall(r"[A-Za-z0-9]+",old["name"].lower()))
        normalized=lambda value:" ".join(value.lower().split())
        if (not terms or any(normalized(value)==normalized(old["name"]) or
                terms<=set(re.findall(r"[A-Za-z0-9]+",value.lower())) for value in candidates)):
            raise Failed("The withdrawn name also matches non-alias current search metadata.")
        expected_status="No matches in available sources. Some kept sources couldn’t be checked."
        print("Ordinary alias witness: exact empty alias index; retained continuation independently verified.",flush=True)
    alias_bytes=alias_path.read_bytes()
    with launched(binary,cwd) as process:
        window,keyboard=enter(ui,process)
        print("Ordinary alias witness phase: cold withdrawn search",flush=True)
        open_search("withdrawn alias")
        require_literal(expected_status,{"status bar","paragraph","static","label","text"},step="cold bounded search status",within=search_dialog)
        if visible_literal("No matches in this scope.",within=search_dialog) is not None:
            raise Failed("Cold bounded search falsely claimed complete scope coverage.")
        if (visible_literal(hit,within=search_dialog) is not None
                or visible_literal(title,{"heading"},within=search_dialog) is not None
                or exact(hit,{"push button"}) is not None
                or exact("Back to results",{"push button"}) is not None):
            raise Failed("Cold ordinary search exposed or opened a withdrawn association.")
        cold_query=ui.wait(process,lambda:exact("Search by name or ID",{"entry","text"}),"Cold search lost the named query.")
        if ui.value(cold_query)!=old["name"]:
            raise Failed("Cold search changed the exact former-name query.")
        keyboard.key("Escape")
        press("Quit")
        if process.wait(timeout=9)!=0:
            raise Failed("Quit after cold withdrawn search failed.")
    if alias_path.read_bytes()!=alias_bytes or any((workspace/name).read_bytes()!=raw for name,raw in {**protected_related,**protected_alias}.items()):
        raise Failed("Cold alias search changed the reviewed journal or protected bytes.")
    print("PRODUCTBRAIN_ORDINARY_CASE_ALIAS_PASS",flush=True)


def gtk_location_field(ui, dialog):
    """Exact same-dialog GTK3 location control, not an arbitrary editable.

    GtkFileChooserWidget (OPEN/SELECT_FOLDER) sets the placeholder
    "Location" rather than a mnemonic label. GtkEntryAccessible exports
    that through its ATK object attribute "placeholder-text".
    Sources: GNOME/gtk gtk-3-24 gtkfilechooserwidget.c/location_entry_setup
    and gtk/a11y/gtkentryaccessible.c/gtk_entry_accessible_get_attributes.
    """
    if dialog is None:
        return None
    api = ui.api
    hits = []
    for node in ui.nodes(dialog):
        if node.getRoleName() not in {"entry", "text"}:
            continue
        node.clearCache()
        if not all(ui.has(node, state) for state in (
                api.STATE_VISIBLE, api.STATE_SHOWING, api.STATE_FOCUSED,
                api.STATE_EDITABLE)):
            continue
        name = ui.label(node).rstrip(":")
        placeholders = [attr.partition(":")[2] for attr in node.getAttributes()
                        if attr.startswith("placeholder-text:")]
        if (name in {"Location", "Location field"} and
                placeholders in ([], ["Location"])) or (
                name == "" and placeholders == ["Location"]):
            hits.append(node)
    return hits[0] if len(hits) == 1 else None


def owned_memo_identity(root,path,body):
    """Exact owned disposable bytes and inode; no symlink or hard link."""
    import stat
    try:
        if root.resolve(strict=True)!=root or path.parent!=root or path.resolve(strict=True)!=path:
            return None
        parent=root.lstat()
        item=path.lstat()
        if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.geteuid()
                or not stat.S_ISREG(item.st_mode) or item.st_uid!=os.geteuid()
                or item.st_nlink!=1 or item.st_size!=len(body) or path.read_bytes()!=body):
            return None
        return (parent.st_dev,parent.st_ino,item.st_dev,item.st_ino,item.st_mtime_ns,item.st_ctime_ns)
    except OSError:
        return None


def select_native_memo_file(ui,process,window,keyboard,fixtures,path,body):
    """Same exact WebKitGTK single-file picker path as native attachment."""
    api=ui.api
    identity=owned_memo_identity(fixtures,path,body)
    if identity is None:
        raise Failed("Memo chooser requires the exact owned disposable file.")
    title="Select File"
    def dialog():
        apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
        hits=[n for app in apps for n in ui.nodes(app) if ui.label(n)==title
              and n.getRoleName() in {"file chooser","dialog","frame"} and ui.has(n,api.STATE_VISIBLE)]
        return hits[0] if len(hits)==1 else None
    def picker_window():
        try:
            active=x11("getactivewindow")
            return active if (active!=keyboard.id and re.fullmatch(r"[1-9][0-9]*",active)
                and x11("getwindowpid",active)==str(process.pid)
                and x11("getwindowname",active)==title and dialog() is not None) else None
        except Unsupported:
            return None
    def picker_field():
        return gtk_location_field(ui,dialog())
    ui.tab_to(process,window,keyboard,lambda:ui.button(window,"Choose memo file",enabled=True),
              "Choose memo file",required=True)
    keyboard.key("Return")
    picker=ui.wait(process,picker_window,"No exact same-process native memo Select File dialog.",unsupported=True)
    def guarded_key(key):
        if picker_window()!=picker:
            raise Failed("Native memo picker identity changed; no keystroke sent.")
        x11("key","--clearmodifiers","--delay","16",key)
    if picker_field() is None:
        guarded_key("ctrl+l")
    field=ui.wait(process,picker_field,"No unique editable memo Location control.",unsupported=True)
    def owns_field():
        return picker_window()==picker and picker_field()==field
    if not owns_field():
        raise Failed("Memo picker lost the exact focused Location field.")
    guarded_key("ctrl+a")
    if not owns_field() or owned_memo_identity(fixtures,path,body)!=identity:
        raise Failed("Memo picker lost the exact field or file identity.")
    x11("type","--clearmodifiers","--delay","18","--",str(path))
    def exact_target():
        return owns_field() and ui.value(field)==str(path) and owned_memo_identity(fixtures,path,body)==identity
    ui.wait(process,lambda:True if exact_target() else None,"Native memo Location did not contain the exact fixed path.")
    def returned():
        return True if dialog() is None and x11("getactivewindow")==keyboard.id else None
    # GTK can consume an initial Return to complete the inline path, as in
    # legacy inspection. Reuse its bounded exact-target retry, never guess.
    class NativeKeys:
        def key(self,key):
            guarded_key(key)
    accept_legacy_location(NativeKeys(),exact_target,returned,
                           lambda predicate,reason,**kwargs:ui.wait(process,predicate,reason,**kwargs))
    ui.wait(process,returned,"Memo chooser did not return to the original ProductBrain window.")
    keyboard.check()
    if owned_memo_identity(fixtures,path,body)!=identity:
        raise Failed("The exact selected memo file changed before acceptance.")


def qualify_native_attachment(api,bus_error,binary,cwd,engine):
    """Real WebKit picker and ordinary evidence workflow; no data writes via owner IPC."""
    import stat
    from tempfile import TemporaryDirectory
    from base64 import b64encode
    from test_approval_owner_ipc import owner
    cwd=cwd.resolve(strict=True)
    profile=Path(os.environ["XDG_DATA_HOME"])
    runtime=Path(os.environ["XDG_RUNTIME_DIR"])/"productbrain"
    workspace=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd/"data" or runtime!=cwd/"run"/"productbrain"
            or (profile/".productbrain-draft-smoke").exists()
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))):
        raise Failed("Native attachment qualification requires the existing isolated unmarked hosted profile.")
    for directory in (cwd,profile,runtime,workspace):
        if (directory.resolve(strict=True)!=directory or directory.stat().st_uid!=os.geteuid()
                or not stat.S_ISDIR(directory.stat().st_mode)):
            raise Failed("Attachment qualification requires owned non-symlink profile directories.")
    with owner(workspace,runtime) as send:
        saved=send("read_draft",None)["record"]
    protected={name:(workspace/name).read_bytes() for name in
               ("drafts-v1.sqlite3","local-approvals-v1.sqlite3","local-private-variants-v1.sqlite3","local-measurements-v1.sqlite3","local-features-v1.sqlite3","local-relationships-v1.sqlite3")}
    ui=Desktop(api,bus_error)
    from contextlib import closing
    import sqlite3
    def attachment_lineage_rows():
        with closing(sqlite3.connect((workspace/"evidence-v1.sqlite3").as_uri()+"?mode=ro",uri=True)) as evidence:
            return tuple(tuple(evidence.execute("SELECT * FROM "+table+" ORDER BY 1,2,3,4,5").fetchall())
                         for table in ("local_lineage_pins","local_lineage_assertions","evidence_origins","evidence_assertion_links"))
    attachment_lineage=attachment_lineage_rows()
    basename="Attachment review.md"
    texts=("Original attachment protects paid editors.\r\n","Corrected attachment protects invited guests.\n")
    references=[]
    with TemporaryDirectory(prefix="pb-attachment-",dir=cwd) as temp:
        fixtures=Path(temp)
        files=[]
        for folder,body in zip(("first","second"),texts):
            sub=fixtures/folder
            sub.mkdir(mode=0o700)
            path=sub/basename
            path.write_bytes(body.encode("ascii"))
            files.append(path)
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            def doc(): return ui.document(window)
            def text_node(label,roles):
                return ui.find(doc(),label,roles) if doc() else None
            def unique(label):
                hits=[n for n in ui.nodes(doc()) if ui.label(n)==label and
                      all(ui.has(n,s) for s in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if doc() else []
                return hits[0] if len(hits)==1 else None
            def words(node):
                try: return " ".join(ui.value(node).split())
                except Unsupported: return ui.label(node)
            def exact_under(node,expected):
                if node is None: return None
                return next((n for n in ui.nodes(node) if ui.has(n,api.STATE_VISIBLE) and
                             (words(n)==expected or " ".join(" ".join(words(leaf) for leaf in ui.nodes(n)
                              if leaf!=n and leaf.getChildCount()==0 and ui.has(leaf,api.STATE_VISIBLE)).split())==expected)),None)
            condition=ui.tab_to(process,window,keyboard,lambda:ui.field(window,"When"),"When",required=True)
            keyboard.key("ctrl+a")
            keyboard.key("BackSpace")
            temporary="Attachment review condition remains unsaved."
            ui.fill(process,window,keyboard,"When",temporary,authorized_values={"When":temporary})
            ui.activate(process,window,keyboard,"Inspect evidence")
            ui.activate(process,window,keyboard,"Open a citation or attach a file")
            ui.wait(process,lambda:text_node("Read the original evidence",{"heading"}),"Manual source reader absent.")
            disclosure="Attach a text or Markdown source"
            ui.tab_to(process,window,keyboard,lambda:unique(disclosure),disclosure,required=True)
            keyboard.key("Return")
            # WebKitGTK default run-file-chooser uses a modal GtkFileChooserNative
            # titled Select File for single-file HTML input (C locale).
            # Never send keys to a dialog whose identity we cannot prove.
            title="Select File"
            def dialog():
                apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
                hits=[n for app in apps for n in ui.nodes(app) if ui.label(n)==title and
                      n.getRoleName() in {"file chooser","dialog","frame"} and ui.has(n,api.STATE_VISIBLE)]
                return hits[0] if len(hits)==1 else None
            def picker_window():
                try:
                    active=x11("getactivewindow")
                    return active if (active!=keyboard.id and re.fullmatch(r"[1-9][0-9]*",active)
                        and x11("getwindowpid",active)==str(process.pid)
                        and x11("getwindowname",active)==title and dialog() is not None) else None
                except Unsupported:
                    return None
            def picker_field():
                return gtk_location_field(ui,dialog())
            def source_file():
                # An ordinary named button invokes the HTML file input's
                # native chooser. Require a unique accessible button; never
                # guess which anonymous WebKit upload control owns focus.
                node=unique("Choose source file")
                return node if node is not None and node.getRoleName()=="push button" else None
            def select_file(path,body):
                if (path not in files or path.resolve(strict=True)!=path or path.parent.parent!=fixtures
                        or path.stat().st_uid!=os.geteuid() or not stat.S_ISREG(path.stat().st_mode)
                        or path.read_bytes()!=body.encode("ascii")):
                    raise Failed("Attachment path is not the exact disposable test file.")
                ui.tab_to(process,window,keyboard,source_file,"Choose source file",required=True)
                keyboard.key("Return")
                try:
                    picker=ui.wait(process,picker_window,"No exact same-process native Select File dialog.",unsupported=True)
                except Unsupported:
                    # Only read same-app active title/roles in this disposable profile.
                    active=x11("getactivewindow")
                    if x11("getwindowpid",active)==str(process.pid):
                        name=x11("getwindowname",active)
                        print(f"Native file chooser diagnostic, same PID title={name[:80]!r}",flush=True)
                    raise
                def guarded_key(key):
                    if picker_window()!=picker: raise Failed("Native file picker identity changed; no input sent.")
                    x11("key","--clearmodifiers","--delay","16",key)
                # Ctrl+L toggles the location prompt when it is already
                # focused. Do not hide a currently proven field.
                if picker_field() is None:
                    guarded_key("ctrl+l")
                field=ui.wait(process,picker_field,
                              "No unique editable Location control in file chooser.",unsupported=True)
                def owns_field():
                    return picker_window()==picker and picker_field()==field
                if not owns_field():
                    raise Failed("Native file picker no longer owns the focused location.")
                guarded_key("ctrl+a")
                if not owns_field():
                    raise Failed("Native file picker no longer owns the focused location.")
                x11("type","--clearmodifiers","--delay","18","--",str(path))
                ui.wait(process,lambda:True if owns_field() and ui.value(field)==str(path) else None,
                        "Native file location was not the exact fixed path.")
                if not owns_field() or ui.value(field)!=str(path):
                    raise Failed("Native file location changed before acceptance.")
                guarded_key("Return")
                ui.wait(process,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,
                        "File chooser did not return to the original ProductBrain window.")
                keyboard.check()
            for i,(path,body) in enumerate(zip(files,texts)):
                select_file(path,body)
                if i:
                    label="Previous citation, only if this is a revision"
                    ui.owner_field_edit(process,window,keyboard,label,references[0],authorized_values={label:references[0]})
                ui.activate(process,window,keyboard,"Attach selected file")
                expected_status=("The new revision was attached. The old citation still points to its original bytes."
                                 if i else "Source attached with its own exact citation.")
                ui.wait(process,lambda:ui.has_status(window,expected_status),"Ordinary attach did not confirm exact source.")
                citation=ui.wait(process,lambda:ui.field(window,"Citation"),"Attachment did not expose its citation.")
                ref=ui.value(citation)
                if not re.fullmatch(r"[A-Za-z0-9:_-]{1,128}#text",ref) or ref in references:
                    raise Failed("Attachment did not expose a distinct bounded exact citation.")
                references.append(ref)
            ui.activate(process,window,keyboard,"Return to evidence list")
            def attachment_return():
                item=ui.button(window,"Open a citation or attach a file",enabled=True)
                if item is not None:
                    item.clearCache()
                    if all(ui.has(item,state) for state in (api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED)):return item
                return None
            ui.wait(process,attachment_return,"Closing the attached source reader did not restore its exact showing opener.")
            # Toolbar DOM order is Filter -> Refresh -> exact attachment
            # opener. Reverse from the witnessed opener, not a forward cycle
            # through the WebKit document and off-document GTK focus contexts.
            allowed_toolbar={"Open a citation or attach a file","Refresh sources","Filter sources"}
            def toolbar_control(name,focused=False):
                root=ui.document(window)
                if root is None:return None
                hits=[]
                for item in ui.nodes(root):
                    if item.getRoleName()!="push button" or ui.label(item)!=name:continue
                    item.clearCache()
                    if all(ui.has(item,state) for state in (api.STATE_VISIBLE,api.STATE_SHOWING,
                                api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):
                        hits.append(item)
                if len(hits)!=1:return None
                return hits[0] if not focused or ui.has(hits[0],api.STATE_FOCUSED) else None
            def reverse_toolbar(previous,target):
                ui.wait(process,lambda:toolbar_control(previous,True),
                        "Attachment toolbar did not expose the exact showing focused "+previous+".")
                ui.wait(process,lambda:toolbar_control(target),
                        "Attachment toolbar did not expose the exact showing enabled "+target+".")
                keyboard.key("shift+Tab")
                try:
                    return ui.wait(process,lambda:toolbar_control(target,True),
                            "Single reverse Tab did not reach the exact "+target+".")
                except Failed:
                    root=ui.document(window)
                    roles={"push button","heading","entry","text","document web","panel","section","link","toggle button"}
                    counts={}
                    for node in ui.nodes(root) if root is not None else ():
                        node.clearCache()
                        if not ui.has(node,api.STATE_FOCUSED):continue
                        role=node.getRoleName()
                        key=(role if role in roles else "other",ui.label(node) if ui.label(node) in allowed_toolbar else "other")
                        counts[key]=counts.get(key,0)+1
                    print(f"Attachment reverse Tab focus categories: {sorted(counts.items())}",flush=True)
                    raise
            reverse_toolbar("Open a citation or attach a file","Refresh sources")
            reverse_toolbar("Refresh sources","Filter sources")
            keyboard.key("Return")
            label="Title or exact citation"
            ui.fill(process,window,keyboard,label,references[0],authorized_values={label:references[0]},required=True)
            def exact_filter_value(expected):
                query=ui.field(window,label)
                if query is None: return None
                query.clearCache()
                return query if ui.has(query,api.STATE_FOCUSED) and ui.value(query)==expected else None
            ui.wait(process,lambda:exact_filter_value(references[0]),"Applied original filter lost its exact accessible name/focus after edit.")
            ui.activate(process,window,keyboard,"Apply filters")
            # Staging a different exact revision then Cancel must retain the
            # applied original filter and restore the exact filter control.
            ui.activate(process,window,keyboard,"Filter sources")
            field=ui.tab_to(process,window,keyboard,lambda:ui.field(window,label),label,required=True)
            if ui.value(field)!=references[0]:
                raise Failed("Reopened filter did not retain the original citation.")
            keyboard.key("ctrl+a")
            keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,label,references[1],authorized_values={label:references[1]},required=True)
            ui.wait(process,lambda:exact_filter_value(references[1]),"Staged correction filter lost its exact accessible name/focus after edit.")
            ui.activate(process,window,keyboard,"Cancel")
            def focused_filter():
                n=ui.button(window,"Filter sources",enabled=True)
                if n is not None: n.clearCache()
                return n if n is not None and ui.has(n,api.STATE_FOCUSED) else None
            ui.wait(process,focused_filter,"Cancel did not restore the exact filter button.")
            ui.wait(process,lambda:None if ui.field(window,label) is not None else True,
                    "Cancelled staged filter panel remained visible.")
            def refresh_stamp():
                # Read only visible bounded timestamp metadata beneath the
                # Evidence heading. Never infer a completed refresh from a
                # button click or a transient status announcement.
                heading=text_node("Evidence",{"heading"})
                listing=heading.parent.parent if heading is not None else None
                if listing is None: return None
                stamps=set()
                for n in ui.nodes(listing):
                    if not ui.has(n,api.STATE_VISIBLE): continue
                    value=words(n)
                    if len(value)>96: continue
                    match=re.fullmatch(r"(?:Last refreshed:\s*)?(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z)\.?",value)
                    if match:
                        stamps.add(datetime.fromisoformat(match.group(1).replace("Z","+00:00")))
                return next(iter(stamps)) if len(stamps)==1 else None
            before=refresh_stamp()
            launched_at=datetime.now(timezone.utc)
            ui.activate(process,window,keyboard,"Refresh sources")
            ui.wait(process,lambda:stamp if (stamp:=refresh_stamp()) is not None and
                    stamp>=launched_at and (before is None or stamp>before) else None,
                    "Refresh did not publish a fresh checked source timestamp.")
            def row(): return unique(basename)
            ui.tab_to(process,window,keyboard,row,"the uniquely filtered first attachment",required=True)
            keyboard.key("Return")
            def first_wording():
                h=text_node(basename,{"heading"})
                return exact_under(h.parent if h else None," ".join(texts[0].split()))
            ui.wait(process,first_wording,"Selected first attachment did not expose original wording.")
            # Exercise the actual reader presentation, not the fixture route.
            ui.activate(process,window,keyboard,"Full-page reader")
            def reader_region(name):
                root=doc()
                if root is None: return None
                hits=[n for n in ui.nodes(root) if ui.label(n)==name and ui.has(n,api.STATE_VISIBLE)]
                return hits[0] if len(hits)==1 else None
            def full_reader():
                region=reader_region("Full-page evidence reader")
                heading=text_node(basename,{"heading"})
                return region if region is not None and heading is not None and any(n==heading for n in ui.nodes(region)) else None
            ui.wait(process,full_reader,"Full-page mode did not expose the selected exact reader.")
            ui.wait(process,first_wording,"Full-page mode changed the selected original wording.")
            ui.reveal_citation(process,window,keyboard,full_reader,"Exact citation","Full-page original citation")
            ui.wait(process,lambda:exact_under(full_reader(),references[0]),"Full-page reader did not preserve the original exact citation.")
            ui.activate(process,window,keyboard,"Compare with corrected revision")
            for title,label,ref,body in zip(("Earlier wording","Revised wording"),
                  ("Earlier exact citation","Revised exact citation"),references,texts):
                def column():
                    heading=text_node(title,{"heading"})
                    return heading.parent if heading else None
                ui.wait(process,lambda:exact_under(column()," ".join(body.split())),"Comparison column lost exact wording.")
                ui.reveal_citation(process,window,keyboard,column,label,"Full-page "+label)
                ui.wait(process,lambda:exact_under(column(),ref),"Comparison column lacked exact citation.")
            keyboard.key("Escape")
            def first_focus():
                h=text_node(basename,{"heading"})
                if h is not None: h.clearCache()
                return h if h is not None and ui.has(h,api.STATE_FOCUSED) else None
            ui.wait(process,first_focus,"Comparison Escape did not restore the first source heading.")
            ui.wait(process,first_wording,"Comparison Escape did not restore the original wording.")
            ui.wait(process,full_reader,"Comparison Escape unexpectedly left full-page mode.")
            keyboard.key("Escape")
            def narrow_reader():
                region=reader_region("Evidence inspector")
                button=ui.button(window,"Full-page reader",enabled=True)
                if button is not None: button.clearCache()
                return region if region is not None and button is not None and ui.has(button,api.STATE_FOCUSED) else None
            ui.wait(process,narrow_reader,"Full-page Escape did not return to the same inspector and its toggle focus.")
            ui.wait(process,first_wording,"Narrowing the reader changed its original wording.")
            keyboard.key("Escape")
            def row_focus():
                n=row()
                if n is not None: n.clearCache()
                return n if n is not None and ui.has(n,api.STATE_FOCUSED) else None
            ui.wait(process,row_focus,"Reader Escape did not return to its own filtered row.")
            ui.activate(process,window,keyboard,"Return to draft")
            def edited():
                n=ui.field(window,"When")
                if n is not None: n.clearCache()
                return n if n is not None and ui.has(n,api.STATE_FOCUSED) and ui.value(n)==temporary else None
            ui.wait(process,edited,"First attachment return lost edited text or native focus.")
            ui.wait(process,lambda:ui.has_status(window,"Unsaved changes"),"Return unexpectedly saved the draft.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0: raise Failed("Quit after native attachment returned an error.")
    with owner(workspace,runtime) as send:
        if send("read_draft",None)["record"]!=saved:
            raise Failed("Attachment workflow changed the durable draft.")
        for i,(ref,body) in enumerate(zip(references,texts)):
            reply=send("read_evidence",{"reference":ref,"start_line":None,"end_line":None,"include_prior":True})
            if (reply.get("state")!="passage" or reply["passage"].get("bytes")!=b64encode(body.encode("ascii")).decode("ascii")
                    or reply["passage"].get("prior")!=(references[0] if i else None)):
                raise Failed("Cold exact source or revision link differs from native attachment.")
    if any((workspace/name).read_bytes()!=raw for name,raw in protected.items()):
        raise Failed("Native attachment unexpectedly changed the draft, approval, private variant or measurement database.")
    if attachment_lineage_rows()!=attachment_lineage:
        raise Failed("Attaching evidence changed prior exact lineage metadata.")
    print("PRODUCTBRAIN_ORDINARY_NATIVE_FIRST_ATTACHMENT_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_EVIDENCE_REFRESH_CANCEL_RETURN_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_FULL_PAGE_EXACT_READER_PASS",flush=True)


LEGACY_PICKER_TITLE = "Choose a sealed ProductBrain backup"


class LegacyPicker(ManagedWindow):
    def __init__(self, process, window_id):
        self.process, self.id = process, window_id
        self.check()

    def check(self, *, active=True):
        if (self.process.poll() is not None or x11("getwindowpid",self.id)!=str(self.process.pid)
                or x11("getwindowname",self.id)!=LEGACY_PICKER_TITLE
                or (active and x11("getactivewindow")!=self.id)):
            raise Failed("The exact legacy picker identity changed; no input sent.")



def accept_legacy_location(native, exact_target, returned, wait):
    """GTK can consume the first Return to finish inline path completion.

    Give the dialog a bounded opportunity to close normally. If it remains,
    a second Return is allowed *only* on the same exact focused entry and
    same disposable immutable file; an unexpected window or field never
    receives a second keystroke. The caller still requires exact return.
    """
    if not exact_target():
        raise Failed("Native legacy picker selection changed before acceptance.")
    native.key("Return")
    try:
        wait(returned, "Native backup picker has not yet closed.", seconds=3)
    except Failed:
        # A completed transition racing the timeout needs no more input.
        if returned() is not None:
            return
        if not exact_target():
            raise Failed("Native legacy picker did not retain the exact focused selection; no retry sent.")
        native.key("Return")


def qualify_legacy_picker(api,bus_error,binary,cwd):
    """Fresh ordinary settings, exact old-schema copy, no current authority."""
    from tempfile import TemporaryDirectory
    from hashlib import sha256
    from contextlib import closing
    import stat, json, sqlite3
    cwd=cwd.resolve(strict=True)
    profile=Path(os.environ["XDG_DATA_HOME"])
    runtime=Path(os.environ["XDG_RUNTIME_DIR"])
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd/"data" or runtime!=cwd/"run"
            or (profile/".productbrain-draft-smoke").exists()):
        raise Failed("Legacy picker requires an isolated ordinary hosted profile.")
    for directory in (cwd,profile,runtime):
        if (directory.resolve(strict=True)!=directory or directory.stat().st_uid!=os.geteuid()
                or not stat.S_ISDIR(directory.stat().st_mode)):
            raise Failed("Legacy picker profile must be an owned non-symlink directory.")
    workspace=profile/"org.productbrain.desktop"/"workspace-v1"
    if os.path.lexists(workspace):
        raise Failed("Legacy picker requires a previously unused profile.")
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    sys.path.insert(0,str(root/"tests"))
    from test_legacy_archive import SCHEMA
    from engine.python.legacy_archive import _MIGRATION, inspect_backup
    ui=Desktop(api,bus_error)
    text="Historical guest policy retains paid editors."
    receipt='{"historical": true}'
    payload=json.dumps({"id":"historical-source","text":text},sort_keys=True)
    version=sha256(payload.encode()).hexdigest()
    with TemporaryDirectory(prefix="pb-legacy-picker-",dir=cwd) as folder:
        fixture=Path(folder).resolve(strict=True)
        selected=fixture/"Sealed v1 archive.sqlite3"
        with closing(sqlite3.connect(selected)) as db,db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO schema_migrations VALUES (1,?,?)",("2026-01-02",_MIGRATION[0]))
            db.execute("INSERT INTO versions VALUES (?,?,?,?)",(version,"historical-source","2026-01-02",payload))
            db.execute("INSERT INTO graph_proposal_jobs VALUES (?,?,?)",("historical-proposal","a"*64,receipt))
        selected.chmod(0o600)
        raw=selected.read_bytes()
        assert inspect_backup(selected)["sources"][0]["text"]==text
        def stores():
            return {p.name:p.read_bytes() for p in workspace.glob("*.sqlite3")}
        # First persist ordinary draft, then capture cold store bytes. The
        # current approval store must stay absent throughout this path.
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            for label,value in FIELDS.items():
                ui.fill(process,window,keyboard,label,value)
            ui.activate(process,window,keyboard,"Save draft")
            ui.wait(process,lambda:ui.button(window,"Review saved case",enabled=True),"Ordinary draft did not save.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:
                raise Failed("Quit before legacy inspection failed.")
        before=stores()
        if "drafts-v1.sqlite3" not in before or "local-approvals-v1.sqlite3" in before:
            raise Failed("Unexpected pre-inspection workspace store state.")
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Settings")
            ui.wait(process,lambda:ui.find(ui.document(window),"Workspace settings",{"heading"}),"Settings did not open.")
            def focused(label,roles):
                doc=ui.document(window)
                node=ui.find(doc,label,roles) if doc else None
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):
                        return node
                return None
            def dialog():
                apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
                matches=[n for app in apps for n in ui.nodes(app) if ui.label(n)==LEGACY_PICKER_TITLE
                         and n.getRoleName() in {"file chooser","dialog","frame"} and ui.has(n,api.STATE_VISIBLE)]
                return matches[0] if len(matches)==1 else None
            def picker():
                try:
                    active=x11("getactivewindow")
                    if (active!=keyboard.id and re.fullmatch(r"[1-9][0-9]*",active)
                            and x11("getwindowpid",active)==str(process.pid)
                            and x11("getwindowname",active)==LEGACY_PICKER_TITLE and dialog() is not None):
                        return LegacyPicker(process,active)
                except Unsupported:
                    return None
                return None
            def location():
                return gtk_location_field(ui,dialog())
            def pick(trigger,cancel=False):
                ui.activate(process,window,keyboard,trigger)
                native=ui.wait(process,picker,"No exact same-PID native legacy picker.",unsupported=True)
                if cancel:
                    native.key("Escape")
                else:
                    info=selected.lstat()
                    identity=(info.st_dev,info.st_ino,info.st_uid)
                    def exact_archive():
                        current=selected.lstat()
                        return (selected.resolve(strict=True)==selected and selected.parent==fixture
                                and (current.st_dev,current.st_ino,current.st_uid)==identity
                                and current.st_uid==os.geteuid() and stat.S_ISREG(current.st_mode)
                                and selected.read_bytes()==raw)
                    if not exact_archive():
                        raise Failed("Not the exact disposable archive path.")
                    if location() is None:
                        native.key("ctrl+l")
                    field=ui.wait(process,location,"No unique visible focused Location entry.",unsupported=True)
                    def owns_field():
                        native.check()
                        return location()==field
                    if not owns_field():
                        raise Failed("Native legacy picker lost exact Location field.")
                    native.key("ctrl+a")
                    if not owns_field():
                        raise Failed("Native legacy picker lost exact Location field.")
                    x11("type","--clearmodifiers","--delay","18","--",str(selected))
                    native.check()
                    ui.wait(process,lambda:True if owns_field() and ui.value(field)==str(selected) else None,
                            "Exact backup path not observed in focused location.")
                    def returned():
                        return True if dialog() is None and x11("getactivewindow")==keyboard.id else None
                    def exact_target():
                        return owns_field() and ui.value(field)==str(selected) and exact_archive()
                    accept_legacy_location(native,exact_target,returned,
                            lambda predicate,reason,**kwargs:ui.wait(process,predicate,reason,**kwargs))
                # Keep the return gate exact: never activate the previous
                # window to manufacture focus restoration. A failed phase
                # reports only fixed labels and same-session booleans.
                phase = "cancel" if cancel else "accept"
                try:
                    ui.wait(process,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,
                            f"Native legacy picker {phase} did not restore original app window.")
                except Failed:
                    try:
                        active = x11("getactivewindow")
                        print("Legacy picker return diagnostic:"
                              f" phase={phase} dialog_visible={dialog() is not None}"
                              f" picker_active={active==native.id} app_active={active==keyboard.id}",flush=True)
                    except Unsupported:
                        pass
                    raise
                keyboard.check()
            choose="Inspect an older backup"
            archive="Historical backup · v0.0.1"
            def visible_content(label,expected):
                doc=ui.document(window)
                if doc is None: return None
                for node in ui.nodes(doc):
                    if ui.label(node)!=label or not ui.has(node,api.STATE_VISIBLE): continue
                    for child in (node,*ui.nodes(node)):
                        try:
                            if ui.value(child)==expected or ui.label(child)==expected:return child
                        except Unsupported:
                            if ui.label(child)==expected:return child
                return None
            def summary():
                return ui.find(ui.document(window),archive,{"heading"})
            pick(choose,cancel=True)
            ui.wait(process,lambda:ui.has_status(window,"No backup selected."),"Cancel did not clear selection.")
            ui.wait(process,lambda:focused(choose,{"push button"}),"Cancel did not restore keyboard focus.")
            pick(choose)
            ui.wait(process,lambda:focused(archive,{"heading"}),"Historical heading did not receive keyboard focus.")
            ui.activate(process,window,keyboard,"Sources (1)")
            ui.wait(process,lambda:focused("Source 1 of 1",{"heading"}),"Source heading did not receive keyboard focus.")
            ui.wait(process,lambda:visible_content("Original archived source text",text),"Exact archived source was not displayed.")
            ui.activate(process,window,keyboard,"Receipts (1)")
            ui.wait(process,lambda:focused("Receipt 1 of 1",{"heading"}),"Receipt heading did not receive keyboard focus.")
            ui.wait(process,lambda:visible_content("Original archived receipt",receipt),"Exact archived receipt was not displayed.")
            ui.wait(process,lambda:ui.has_status(window,"Historical proposal receipt · not a current approval"),
                    "Historical receipt was not distinguished from current approval.")
            ui.activate(process,window,keyboard,"Recheck copy integrity")
            ui.wait(process,lambda:ui.has_status(window,"The same selected historical copy passed its integrity recheck. No restore was performed."),
                    "Read-only integrity recheck did not pass.")
            ui.wait(process,lambda:focused(archive,{"heading"}),"Recheck did not restore historical heading.")
            if visible_content("Original archived receipt",receipt) is not None:
                raise Failed("Recheck retained earlier record preview.")
            # Replace the selected file with identical bytes but a new inode.
            replacement=fixture/"replacement"
            replacement.write_bytes(raw);replacement.chmod(0o600);replacement.replace(selected)
            ui.activate(process,window,keyboard,"Sources (1)")
            ui.wait(process,lambda:ui.has_status(window,"This record could not be read. The backup may have changed or the selection may have expired. Inspect the copy again."),
                    "Replaced selected archive did not invalidate its token.")
            if visible_content("Original archived source text",text) is not None:
                raise Failed("Replaced archive retained stale content.")
            ui.activate(process,window,keyboard,"Recheck copy integrity")
            ui.wait(process,lambda:ui.has_status(window,"Integrity recheck failed or the selection expired. Inspect the sealed copy again. Nothing was restored."),
                    "Recheck of invalidated selection did not fail closed.")
            ui.wait(process,lambda:focused(choose,{"push button"}),"Failed recheck did not restore launcher.")
            if summary() is not None: raise Failed("Failed recheck retained stale summary.")
            pick(choose)
            ui.wait(process,lambda:focused(archive,{"heading"}),"Fresh selection failed before replacement cancel.")
            pick("Inspect another backup",cancel=True)
            ui.wait(process,lambda:focused(choose,{"push button"}),"Replacement cancel did not restore exact launcher.")
            if summary() is not None: raise Failed("Cancel retained the prior archive.")
            pick(choose)
            ui.wait(process,lambda:focused(archive,{"heading"}),"Fresh selection did not reopen historical heading.")
            ui.activate(process,window,keyboard,"Close backup")
            ui.wait(process,lambda:focused(choose,{"push button"}),"Close did not restore keyboard focus.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:
                raise Failed("Ordinary Quit after legacy inspection failed.")
        if selected.read_bytes()!=raw or list(fixture.iterdir())!=[selected] or stores()!=before:
            raise Failed("Legacy inspection wrote archive bytes, sidecars or current durable stores.")
    print("PRODUCTBRAIN_ORDINARY_LEGACY_ARCHIVE_PICKER_PASS",flush=True)


PICKER_TITLE = "Choose a folder with product notes"


def gtk_discovery_accept_button(ui, dialog, *, label="Preview folder"):
    """The exact custom action declared by choose_discovery_folder in Rust."""
    if dialog is None:
        return None
    api=ui.api
    hits=[]
    for node in ui.nodes(dialog):
        if node.getRoleName()!="push button" or ui.label(node)!=label:
            continue
        node.clearCache()
        if all(ui.has(node,state) for state in (
                api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_SENSITIVE)):
            hits.append(node)
    return hits[0] if len(hits)==1 else None


def gtk_discovery_folder_row(ui, dialog, parent_name, folder_name, *, selected=False):
    """Verify the exact disposable parent breadcrumb and unique folder cell."""
    if dialog is None:
        return None
    api=ui.api
    crumbs=[]
    rows=[]
    for node in ui.nodes(dialog):
        role=node.getRoleName()
        label=ui.label(node)
        if role not in {"push button","toggle button","table cell","table row"}:
            continue
        node.clearCache()
        if not all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_SHOWING)):
            continue
        # GTK GtkPathBar marks the current directory's toggle active.
        # Merely seeing an ancestor breadcrumb is not sufficient.
        if role=="toggle button" and label==parent_name and ui.has(node,api.STATE_CHECKED):
            crumbs.append(node)
        if role in {"table cell","table row"} and label==folder_name:
            rows.append(node)
    if len(crumbs)!=1 or len(rows)!=1:
        return None
    return rows[0] if not selected or ui.has(rows[0],api.STATE_SELECTED) else None


class DiscoveryPicker(ManagedWindow):
    """Separate X11 identity for one known in-process GTK native picker."""
    def __init__(self, process, window_id, root, *, title=PICKER_TITLE):
        self.process=process
        self.id=window_id
        self.root=root
        self.title=title
        self.check()
        self.root_identity=self.directory_identity()
        self.parent_identity=self.directory_identity(self.root.parent)

    def check(self, *, active=True):
        if (self.process.poll() is not None or x11("getwindowpid",self.id)!=str(self.process.pid)
                or x11("getwindowname",self.id)!=self.title
                or (active and x11("getactivewindow")!=self.id)):
            raise Failed("The exact native picker lost its verified X11 identity; no key was sent.")

    def directory_identity(self, path=None):
        import stat
        path=self.root if path is None else path
        try:
            info=path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid()
                    or path.resolve(strict=True)!=path):
                raise Failed("The disposable folder is not an owned non-symlink directory.")
            return (info.st_dev,info.st_ino,info.st_uid)
        except OSError as error:
            raise Failed("The exact disposable folder could not be verified.") from error

    def location_matches(self, observed):
        # GTK SELECT_FOLDER completion may append exactly one separator.
        # Never normalize arbitrary input or resolve an observed alternative.
        if observed not in (str(self.root),str(self.root)+os.sep):
            return False
        self.check()
        return self.directory_identity()==self.root_identity

    def parent_matches(self, observed):
        self.check()
        return (observed in (str(self.root.parent),str(self.root.parent)+os.sep)
                and self.directory_identity(self.root.parent)==self.parent_identity
                and self.directory_identity()==self.root_identity)

    def click_verified(self, locate, guard, bounds, *, observe=None):
        """A bounded single pointer action; exact controller/selection proof is repeated."""
        read=observe if observe is not None else lambda operation:operation()
        # Only AX observation is retryable; no pointer action or Save is
        # inside the callback. The same exact target must survive both reads.
        def observe_target():
            self.check()
            target=locate()
            if target is None or not guard():
                raise Failed("Verified chooser target unavailable; no click sent.")
            return target
        target=read(observe_target)
        def point():
            self.check()
            current=locate()
            if current!=target or not guard():
                raise Failed("Verified chooser target changed; no click sent.")
            x,y,w,h=bounds(current)
            geometry=dict(line.split("=",1) for line in x11("getwindowgeometry","--shell",self.id).splitlines() if "=" in line)
            try:
                gx,gy,gw,gh=(int(geometry[k]) for k in ("X","Y","WIDTH","HEIGHT"))
            except (KeyError,ValueError) as error:
                raise Failed("Native chooser geometry unavailable; no click sent.") from error
            if (geometry.get("WINDOW")!=self.id or w<=0 or h<=0 or gw<=0 or gh<=0
                    or not (gx<=x and gy<=y and x+w<=gx+gw and y+h<=gy+gh)):
                raise Failed("Verified chooser target outside window; no click sent.")
            return (x+w//2,y+h//2)
        px,py=read(point)
        self.check()
        x11("mousemove",str(px),str(py))
        pointer=dict(line.split("=",1) for line in x11("getmouselocation","--shell").splitlines() if "=" in line)
        if read(point)!=(px,py) or pointer.get("X")!=str(px) or pointer.get("Y")!=str(py):
            raise Failed("Verified chooser target or pointer moved; no click sent.")
        self.check()
        x11("click","1")

    def accept_root(self, read_location, locate_button, bounds):
        """Explicit native action on the exact button; AT-SPI is observation only.

        GTK uses the previously focused location entry for a dialog action
        button (gtkfilechooserwidget.c gtk_file_chooser_widget_should_respond).
        Avoid Tab through the tree view, which can change selection semantics.
        The actual pointer is used only on this private test display.
        """
        self.check()
        button = locate_button()
        if button is None or not self.location_matches(read_location()):
            raise Failed("The exact folder and Preview folder button must be verified before acceptance.")
        def point():
            self.check()
            if locate_button()!=button or not self.location_matches(read_location()):
                raise Failed("The exact chooser destination or action changed; no click was sent.")
            x,y,w,h=bounds(button)
            geometry=dict(line.split("=",1) for line in x11("getwindowgeometry","--shell",self.id).splitlines() if "=" in line)
            try:
                gx,gy,gw,gh=(int(geometry[k]) for k in ("X","Y","WIDTH","HEIGHT"))
            except (KeyError,ValueError) as error:
                raise Failed("Native chooser geometry unavailable; no click was sent.") from error
            if (geometry.get("WINDOW")!=self.id or w<=0 or h<=0 or gw<=0 or gh<=0
                    or not (gx<=x and gy<=y and x+w<=gx+gw and y+h<=gy+gh)):
                raise Failed("Preview folder button is outside the verified chooser; no click was sent.")
            return (x+w//2,y+h//2)
        px,py=point()
        self.check()
        x11("mousemove",str(px),str(py))
        if point()!=(px,py):
            raise Failed("Preview folder button moved; no click was sent.")
        pointer=dict(line.split("=",1) for line in x11("getmouselocation","--shell").splitlines() if "=" in line)
        if pointer.get("X")!=str(px) or pointer.get("Y")!=str(py):
            raise Failed("Native pointer position changed; no click was sent.")
        self.check()
        if point()!=(px,py):
            raise Failed("Exact chooser destination or button moved before native acceptance.")
        self.check()
        x11("click","1")

    def type_root(self, editable):
        self.check()
        if not editable() or self.directory_identity()!=self.root_identity:
            raise Failed("A verified focused picker destination and the exact disposable folder are required.")
        # Match the installedly-qualified GTK Select File input: one
        # xdotool typing operation, not a process per character. Between
        # individual commands GTK location completion can update the entry's
        # selection. The hosted display is private; scope this operation to
        # the exact active chooser and focused field on both sides.
        self.check()
        if not editable():
            raise Failed("Picker destination lost editable focus before typing.")
        x11("type","--clearmodifiers","--delay","18","--",str(self.root))
        self.check()
        if not editable():
            raise Failed("Picker destination lost editable focus after typing.")


def select_native_artifact_folder(ui,process,window,keyboard,folder,format_name,*,cancel=False,trigger="Save reviewed copy…",selected_home=None):
    """Purpose-specific native Save chooser; no unverified keys or paths."""
    api=ui.api
    home=Path(selected_home if selected_home is not None else os.environ["HOME"]).resolve(strict=True)
    if folder.parent!=home or folder.resolve(strict=True)!=folder:
        raise Failed("Document qualification requires an exact disposable HOME folder.")
    title=f"Save private {format_name} document"
    def dialog():
        apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
        nodes=[node for app in apps for node in ui.nodes(app) if node.getRoleName() in {"file chooser","dialog","frame"}
               and ui.label(node)==title and ui.has(node,api.STATE_VISIBLE)]
        return nodes[0] if len(nodes)==1 else None
    def picker_instance():
        try:
            active=x11("getactivewindow")
            if (not re.fullmatch(r"[1-9][0-9]*",active) or x11("getwindowpid",active)!=str(process.pid)
                    or x11("getwindowname",active)!=title or dialog() is None):return None
            return DiscoveryPicker(process,active,folder,title=title)
        except Unsupported:return None
    def note(stage):
        if ui.recheck_replaced_reads:print("Native serializer chooser stage: "+stage,flush=True)
    observe=(lambda read:ui.replaced_read(process,read,"Exact document chooser observation")) if ui.recheck_replaced_reads else None
    note("dialog")
    ui.activate(process,window,keyboard,trigger)
    picker=ui.wait(process,picker_instance,"No verified native local document folder chooser.",unsupported=True)
    if cancel:
        picker.key("Escape")
    else:
        def identities():
            return (picker.directory_identity(home)==picker.parent_identity
                    and picker.directory_identity()==picker.root_identity)
        if not identities():raise Failed("The exact private destination changed.")
        picker.key("alt+Home")
        def row(selected=False):
            picker.check()
            return gtk_discovery_folder_row(ui,dialog(),home.name,folder.name,selected=selected)
        def parent_verified():
            return identities() and row() is not None
        def bounds(node):
            return tuple(node.queryComponent().getExtents(api.DESKTOP_COORDS))
        ui.wait(process,row,"No exact private document folder row.",unsupported=True)
        note("row-preclick")
        picker.click_verified(row,parent_verified,bounds,observe=observe)
        note("row-clicked")
        ui.wait(process,lambda:row(True),"Exact private document folder was not selected.")
        def accept():
            picker.check()
            return gtk_discovery_accept_button(ui,dialog(),label="Save private copy")
        ui.wait(process,accept,"No exact native Save private copy action.",unsupported=True)
        note("accept-preclick")
        picker.click_verified(accept,lambda:parent_verified() and row(True) is not None,bounds,observe=observe)
        note("accept-clicked")
    def returned():
        try:return True if dialog() is None and x11("getactivewindow")==keyboard.id else None
        except Unsupported:return None
    ui.wait(process,returned,"Local document chooser did not return to ProductBrain.")
    keyboard.check()
    note("returned")


def kernel_stat_device(device):
    """Convert userspace st_dev into Linux kernel dev_t as printed in fdinfo."""
    major,minor=os.major(device),os.minor(device)
    if not (0<=major<1<<12 and 0<=minor<1<<20):
        raise Failed("Device identity cannot be represented by Linux kernel dev_t.")
    return (major<<20)|minor


def allocate_distinct_disposable_leaf(parent,raw,forbidden):
    """Allocate a fresh exact leaf; recycled unlinked inodes are not new IDs.

    Retain only newly created empty collision candidates until a distinct
    inode is allocated. Never hold an old watched file descriptor open: the
    actual kernel IN_IGNORED transition is part of the qualification.
    """
    import stat
    import tempfile
    occupied=[]
    chosen=None
    try:
        for _ in range(8):
            fd,name=tempfile.mkstemp(prefix=".editor-",dir=parent)
            path=Path(name)
            with os.fdopen(fd,"wb") as output:
                info=os.fstat(output.fileno());named=path.lstat()
                key=(info.st_ino,kernel_stat_device(info.st_dev))
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid()
                        or (named.st_dev,named.st_ino)!=(info.st_dev,info.st_ino)):
                    raise Failed("Disposable replacement candidate identity is unavailable.")
                occupied.append((path,key))
                if key in forbidden:
                    continue
                output.write(raw)
            chosen=path
            return chosen
        raise Failed("No distinct disposable replacement inode was available within the bound.")
    finally:
        for path,key in occupied:
            if path==chosen:continue
            info=path.lstat()
            if (info.st_ino,kernel_stat_device(info.st_dev))!=key or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
                raise Failed("Disposable replacement collision candidate changed identity.")
            path.unlink()


def kernel_leaf_watch_rows(data):
    """Only inotify descriptor metadata; no source paths or file contents."""
    rows=[]
    for line in data.splitlines():
        if not line.startswith("inotify "):continue
        match=re.match(r"inotify wd:[0-9a-f]+ ino:([0-9a-f]+) sdev:([0-9a-f]+) mask:([0-9a-f]+) ",line)
        if match is None:raise Failed("Unrecognized kernel leaf notification metadata.")
        rows.append(tuple(int(value,16) for value in match.groups()))
    return tuple(rows)


def qualify_discovery_picker(api,bus_error,binary,cwd,watch_engine=None,*,missed_local_watch=False):
    import stat
    from tempfile import TemporaryDirectory
    cwd=cwd.resolve(strict=True)
    profile=Path(os.environ["XDG_DATA_HOME"])
    runtime=Path(os.environ["XDG_RUNTIME_DIR"])
    home=Path(os.environ["HOME"])
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd/"data" or runtime!=cwd/"run"
            or home!=cwd/"home" or home.resolve(strict=True)!=home
            or profile.resolve(strict=True)!=profile or runtime.resolve(strict=True)!=runtime
            or (profile/".productbrain-draft-smoke").exists()):
        raise Failed("Discovery picker witness requires a private unmarked hosted profile.")
    for directory in (cwd,profile,runtime,home):
        info=directory.stat()
        if info.st_uid!=os.geteuid() or not stat.S_ISDIR(info.st_mode) or directory.is_symlink():
            raise Failed("Discovery picker profile must be an owned directory.")
    workspace=profile/"org.productbrain.desktop"/"workspace-v1"
    if workspace.exists() or workspace.is_symlink():
        raise Failed("Discovery picker qualification requires a brand-new profile.")
    ui=Desktop(api,bus_error)
    removed=(
        "discovery-staging-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3",
        "reviewed-checks-v1.sqlite3",
    )
    def stores_absent():
        if any(os.path.lexists(workspace/name) for name in removed):
            raise Failed("A preview, cancel or rejected stage wrote a staging, retained, or approval store.")
    # A unique owned folder directly in the isolated HOME avoids fragile
    # GTK filename autocomplete entirely. No production picker bypass.
    with TemporaryDirectory(prefix="Owner-selected-notes-",dir=home) as temp:
        selected=Path(temp).resolve(strict=True)
        detached=selected.with_name(selected.name+"-renamed")
        expected_sources={
            "A/Plan.md":b"# First plan\nDisposable first product notes.\n",
            "B/Plan.md":b"# Second plan\r\nDisposable second product notes.\r\n",
            "C.md":b"# Earlier note\nDisposable third source.\n",
            "D.md":b"# Later note\nDisposable fourth source.\n",
        }
        for name,raw in expected_sources.items():
            path=selected/name
            path.parent.mkdir(mode=0o700,exist_ok=True)
            path.write_bytes(raw)
        (selected/"Invalid.md").write_bytes(b"\xff\xfe")
        (selected/"Oversize.md").write_bytes(b"x"*(128*1024+1))
        (selected/"Unsupported.bin").write_bytes(b"unsupported")
        def staged_snapshot(count, *, retained=False):
            import sqlite3
            from contextlib import closing
            from hashlib import sha256
            path=workspace/"discovery-staging-v1.sqlite3"
            info=path.lstat()
            if (path.resolve(strict=True)!=path or not stat.S_ISREG(info.st_mode)
                    or info.st_uid!=os.geteuid()):
                raise Failed("Discovery staging snapshot is not the exact private owner store.")
            if any(os.path.lexists(workspace/name) for name in removed[2 if retained else 1:]):
                raise Failed("Ordinary discovery staged bytes crossed into retained or approved stores.")
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                rows=db.execute("SELECT product,root,path,digest,raw FROM staged_source ORDER BY path").fetchall()
            if (len(rows)!=count or len({(row[0],row[1]) for row in rows})!=1
                    or {row[2] for row in rows}!=set(sorted(expected_sources)[:count])
                    or any(row[4]!=expected_sources[row[2]] or sha256(row[4]).hexdigest()!=row[3] for row in rows)):
                raise Failed("Staged source identities or exact bytes differ from the approved disposable selection.")
            return rows
        def retained_snapshot():
            import sqlite3
            from contextlib import closing
            from hashlib import sha256
            path=workspace/"evidence-v1.sqlite3"
            info=path.lstat()
            if (path.resolve(strict=True)!=path or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid()
                    or any(os.path.lexists(workspace/name) for name in removed[2:])):
                raise Failed("Kept evidence must remain in its exact owner store without approval.")
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                rows=db.execute("""SELECT e.product,e.source_id,e.revision,e.caption,e.raw,e.content_sha,r.origin
                    FROM retained_discovery_evidence r JOIN evidence_revisions e
                    ON e.product=r.product AND e.revision=r.revision ORDER BY r.rowid DESC""").fetchall()
                total=db.execute("SELECT count(*) FROM evidence_revisions").fetchone()[0]
            staged={row[2]:row for row in staged_snapshot(4,retained=True)}
            expected_kept=[staged["B/Plan.md"],staged["A/Plan.md"]]
            expected_origins=[sha256((row[1]+"\0"+row[2]).encode("utf-8")).hexdigest() for row in expected_kept]
            if (len(rows)!=2 or total!=2 or len({row[0] for row in rows})!=1
                    or len({row[1] for row in rows})!=2 or len({row[2] for row in rows})!=2
                    or [row[6] for row in rows]!=expected_origins
                    or [row[0] for row in rows]!=[row[0] for row in expected_kept]
                    or [row[4] for row in rows]!=[row[4] for row in expected_kept]
                    or any(row[3]!="Plan.md" or sha256(row[4]).hexdigest()!=row[5]
                           or any(not re.fullmatch(r"[0-9a-f]{32}",row[index]) for index in (1,2))
                           for row in rows)):
                raise Failed("Kept sources were duplicated, merged, misbound or changed.")
            return rows
        def quote_visible(window,label,raw):
            doc=ui.document(window)
            if doc is None:
                return None
            region=ui.find(doc,label,{"region","landmark","section","panel","text","paragraph"})
            if region is None:
                return None
            expected=" ".join(raw.decode().split())
            parts=[]
            for node in (region,*ui.nodes(region)):
                if not ui.has(node,api.STATE_VISIBLE):
                    continue
                try:
                    value=ui.value(node)
                    if " ".join(value.split())==expected:
                        return True
                    if node!=region and node.getChildCount()==0 and value:
                        parts.append(value)
                except Unsupported:
                    value=ui.label(node)
                    if " ".join(value.split())==expected:
                        return True
                    if node!=region and node.getChildCount()==0 and value:
                        parts.append(value)
            return True if " ".join(" ".join(parts).split())==expected else None

        def evidence_read_both(process,window,keyboard,receipts):
            ui.activate(process,window,keyboard,"Evidence")
            for position,record in enumerate(receipts,start=1):
                label=f"Plan.md · source {position} of 2"
                ui.activate(process,window,keyboard,label)
                ui.wait(process,lambda:quote_visible(window,"Cited source text",record[4]),
                        "The exact selected kept source did not expose its wording.")
                def inspector():
                    doc=ui.document(window)
                    if doc is None:return None
                    hits=[node for node in ui.nodes(doc) if ui.label(node)=="Evidence inspector" and
                          ui.has(node,api.STATE_VISIBLE)]
                    return hits[0] if len(hits)==1 else None
                ui.reveal_citation(process,window,keyboard,inspector,"Exact citation","Exact retained citation disclosure")
                def citation_visible():
                    area=inspector()
                    if area is None:return None
                    expected=record[2]+"#text"
                    for node in ui.nodes(area):
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        if ui.label(node)==expected:return True
                        try:
                            if ui.value(node).strip()==expected:return True
                        except Unsupported:pass
                    return None
                ui.wait(process,citation_visible,"Source library did not expose its exact retained receipt.")
                keyboard.key("Escape")
                def focused_row():
                    row=ui.button(window,label,enabled=True)
                    if row is not None:
                        row.clearCache()
                        return row if ui.has(row,api.STATE_FOCUSED) else None
                    return None
                ui.wait(process,focused_row,"Source library did not restore focus to the exact selected row.")
        with launched(binary,cwd) as process:
            window=ui.wait(process,lambda:ui.window(process),"Installed ProductBrain window not exposed",unsupported=True)
            ui.wait(process,lambda:ui.document(window),"Installed onboarding accessibility tree not exposed",unsupported=True)
            keyboard=ManagedWindow(process)
            choose="Choose a folder to preview"
            stage="Stage reviewed files"
            ui.activate(process,window,keyboard,"Import product notes",prefix=True)
            def native_dialog():
                app=next((item for item in api.Registry.getDesktop(0) if item.get_process_id()==process.pid),None)
                if app is None:
                    return None
                matches=[item for item in ui.nodes(app) if item.getRoleName() in {"file chooser","dialog","frame"}
                         and ui.label(item)==PICKER_TITLE and ui.has(item,api.STATE_VISIBLE)]
                return matches[0] if len(matches)==1 else None
            def picker_instance():
                try:
                    active=x11("getactivewindow")
                    if (not re.fullmatch(r"[1-9][0-9]*",active) or
                        x11("getwindowpid",active)!=str(process.pid) or
                        x11("getwindowname",active)!=PICKER_TITLE or native_dialog() is None):
                        return None
                    return DiscoveryPicker(process,active,selected)
                except Unsupported:
                    # The WM may be moving focus; do not send input while the
                    # target's process/title/role is not simultaneously known.
                    return None
            def pick(trigger,cancel=False):
                ui.activate(process,window,keyboard,trigger)
                picker=ui.wait(process,picker_instance,"No same-PID, exact-title native GTK chooser exposed",unsupported=True)
                if cancel:
                    picker.key("Escape")
                else:
                    # GTK 3.24 FileChooserWidget::home-folder binds Alt+Home.
                    # Navigate only the already verified dialog, then prove
                    # the current Home breadcrumb and unique nonce folder.
                    # https://docs.gtk.org/gtk3/signal.FileChooserWidget.home-folder.html
                    def parent_identity_verified():
                        return (picker.root.parent==home and
                                picker.directory_identity(home)==picker.parent_identity and
                                picker.directory_identity()==picker.root_identity)
                    if not parent_identity_verified():
                        raise Failed("Exact disposable home destination unavailable.")
                    picker.key("alt+Home")
                    def row(*, selected_only=False):
                        picker.check()
                        return gtk_discovery_folder_row(ui,native_dialog(),home.name,selected.name,
                                                        selected=selected_only)
                    def parent_verified():
                        return row() is not None and parent_identity_verified()
                    def bounds(node):
                        return tuple(node.queryComponent().getExtents(api.DESKTOP_COORDS))
                    ui.wait(process,row,"No exact owned parent breadcrumb and target folder row",unsupported=True)
                    picker.click_verified(row,parent_verified,bounds)
                    ui.wait(process,lambda:row(selected_only=True),"Exact folder row was not selected")
                    def accept_button():
                        picker.check()
                        return gtk_discovery_accept_button(ui,native_dialog())
                    ui.wait(process,accept_button,"No enabled exact Preview folder button",unsupported=True)
                    picker.click_verified(accept_button,lambda:parent_verified() and row(selected_only=True) is not None,
                                          bounds)
                def returned():
                    try:
                        return True if native_dialog() is None and x11("getactivewindow")==keyboard.id else None
                    except Unsupported:
                        return None
                ui.wait(process,returned,"The native chooser did not return to its original application")
                keyboard.check()
            def preview():
                doc=ui.document(window)
                if doc is None:
                    return None
                heading=ui.find(doc,selected.name,{"heading"})
                return heading if heading and ui.button(window,stage,enabled=True) else None

            def exact_review_text(expected, *, scope=None):
                doc=scope if scope is not None else ui.document(window)
                if doc is None:
                    return None
                for node in ui.nodes(doc):
                    if node.getRoleName() not in {"list item","paragraph","text","static","label"}:
                        continue
                    if not ui.has(node,api.STATE_VISIBLE):
                        continue
                    try:
                        if ui.label(node)==expected or ui.value(node).strip()==expected:
                            return True
                    except Unsupported:
                        if ui.label(node)==expected:
                            return True
                    if node.getRoleName()=="list item":
                        words=[]
                        for leaf in ui.nodes(node):
                            if leaf!=node and leaf.getChildCount()==0 and ui.has(leaf,api.STATE_VISIBLE):
                                try: words.append(ui.value(leaf))
                                except Unsupported: words.append(ui.label(leaf))
                        if " ".join(" ".join(words).split())==expected:
                            return True
                return None
            pick(choose,cancel=True)
            ui.wait(process,lambda:ui.has_status(window,"No folder selected."),"Cancel did not return to empty discovery.")
            if ui.button(window,stage) is not None:
                raise Failed("Cancel created a resumable selection.")
            stores_absent()
            pick(choose)
            ui.wait(process,preview,"The exact disposable folder was not previewed.")
            for expected in ("5 ready · 2 excluded",
                             "Text and Markdown only. Up to 128 KiB per file and 768 KiB per scan.",
                             "A/Plan.md: Ready","B/Plan.md: Ready","Invalid.md: Ready",
                             "Oversize.md: Over size limit","Unsupported.bin: Not text or Markdown"):
                ui.wait(process,lambda:exact_review_text(expected),"Selected source preview did not expose exact limits or exclusion.")
            pick("Choose another folder",cancel=True)
            ui.wait(process,lambda:ui.has_status(window,"Folder selection cancelled. The previous preview is unchanged."),
                    "Cancel of a replacement did not preserve the current preview.")
            ui.wait(process,preview,"The exact pre-existing preview was lost.")
            stores_absent()
            recovery_text="The folder is unavailable or changed. Choose it again to review what can be resumed."
            def reject_and_reselect(action):
                ui.activate(process,window,keyboard,action)
                def recovery_heading():
                    doc=ui.document(window)
                    node=ui.find(doc,recovery_text,{"heading"}) if doc is not None else None
                    return node if node is not None and ui.has(node,api.STATE_SHOWING) else None
                try:
                    heading=ui.wait(process,recovery_heading,"The exact recovery heading was not exposed after reject.")
                    def focused_heading():
                        heading.clearCache()
                        return True if recovery_heading()==heading and ui.has(heading,api.STATE_FOCUSED) else None
                    ui.wait(process,focused_heading,"Recovery heading did not receive native keyboard focus.")
                except Failed:
                    print("Discovery stale-folder diagnostic:"
                          f" heading_visible={recovery_heading() is not None}"
                          f" choose_visible={ui.button(window,choose,enabled=True) is not None}"
                          f" stage_visible={ui.button(window,stage) is not None}"
                          f" resume_visible={ui.button(window,'Resume staging') is not None}"
                          f" store_present={any(os.path.lexists(workspace/name) for name in removed)}",flush=True)
                    raise
                if (ui.button(window,stage) is not None or ui.button(window,"Resume staging") is not None
                        or ui.button(window,"Stage and pause after one batch") is not None or preview() is not None):
                    raise Failed("The invalid preview remained available for stage or resume.")
                keyboard.key("Tab")
                def focused_choose():
                    target=ui.button(window,choose,enabled=True)
                    if target is not None:
                        target.clearCache()
                        if ui.has(target,api.STATE_FOCUSED):
                            return target
                    return None
                ui.wait(process,focused_choose,"Recovery heading did not Tab directly to Choose.")

            selected.rename(detached)
            try:
                reject_and_reselect(stage)
                stores_absent()
            finally:
                detached.rename(selected)
            pick(choose)
            ui.wait(process,preview,"Fresh selection did not preview the restored exact folder.")
            stores_absent()
            # A normal explicit one-batch control is deterministic, unlike
            # racing an in-flight automatic loop to click Pause.
            ui.activate(process,window,keyboard,"Stage and pause after one batch")
            ui.wait(process,lambda:ui.button(window,"Resume staging",enabled=True),"One batch did not leave a Resume action.")
            partial=staged_snapshot(3)
            selected.rename(detached)
            try:
                reject_and_reselect("Resume staging")
                if staged_snapshot(3)!=partial:
                    raise Failed("Reject modified the completed partial staging snapshot.")
            finally:
                detached.rename(selected)
            pick(choose)
            ui.wait(process,preview,"Explicit reselection did not recreate the reviewed preview.")
            ui.activate(process,window,keyboard,stage)
            def review():
                doc=ui.document(window)
                return ui.find(doc,"Your notes are staged",{"heading"}) if doc is not None else None
            ui.wait(process,review,"Ordinary resumed batch did not reach staged review.")
            ui.wait(process,lambda:exact_review_text("Invalid.md: Unreadable or changed"),
                    "Corrupt UTF-8 source was not localized as skipped.")
            complete=staged_snapshot(4)
            if complete[:3]!=partial:
                raise Failed("Resume changed earlier source identities or bytes.")
            ui.activate(process,window,keyboard,"← Starting points")
            ui.activate(process,window,keyboard,"Import product notes",prefix=True)
            pick("Choose another folder")
            ui.wait(process,preview,"Unchanged second scan did not recreate reviewed preview.")
            ui.activate(process,window,keyboard,stage)
            ui.wait(process,review,"Second unchanged scan did not reach staged review.")
            if staged_snapshot(4)!=complete:
                raise Failed("Second unchanged scan changed source identities or created duplicates.")
            # Explicitly enter ordinary Product and keep two inspected
            # originals, never the corrupt or excluded rows. No fixture bridge.
            ui.activate(process,window,keyboard,"Open my product")
            ui.activate(process,window,keyboard,"Product")
            def stage_in_product(trigger):
                pick(trigger)
                ui.activate(process,window,keyboard,stage)
                ui.wait(process,lambda:ui.has_status(window,"Sources staged. No product knowledge was approved."),
                        "Ordinary Product discovery did not finish staging.")
                for invalid in ("Invalid.md","Oversize.md","Unsupported.bin"):
                    if ui.button(window,"Review staged wording: "+invalid) is not None:
                        raise Failed("Corrupt or excluded input was offered for retaining.")
            def keep(path):
                ui.activate(process,window,keyboard,"Review staged wording: "+path)
                ui.wait(process,lambda:quote_visible(window,"Original staged wording",expected_sources[path]),
                        "The exact staged source did not expose its wording.")
                ui.activate(process,window,keyboard,"Keep as evidence")
                ui.wait(process,lambda:ui.button(window,"Kept as evidence"),"Explicit source retention did not complete.")
                ui.activate(process,window,keyboard,"Close staged wording")
            stage_in_product("Preview a source folder")
            keep("A/Plan.md")
            keep("B/Plan.md")
            receipts=retained_snapshot()
            stage_in_product("Preview another folder")
            keep("A/Plan.md")
            keep("B/Plan.md")
            if retained_snapshot()!=receipts or staged_snapshot(4,retained=True)!=complete:
                raise Failed("Same-root retry duplicated kept sources or changed staged bytes.")
            # The exact B/Plan.md selection just came from the real native
            # picker and the real kept-evidence control, not an injected path.
            # Observe kernel open/access counts on B and unrelated A only.
            import ctypes,struct
            libc=ctypes.CDLL(None,use_errno=True)
            watch_fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
            if watch_fd<0:raise Unsupported("Local connector file-open observation unavailable.")
            try:
                source=selected/"B/Plan.md"
                other=selected/"A/Plan.md"
                watched_b=libc.inotify_add_watch(watch_fd,os.fsencode(source),0x20|0x1)
                watched_a=libc.inotify_add_watch(watch_fd,os.fsencode(other),0x20|0x1)
                if watched_b<0 or watched_a<0 or watched_b==watched_a:
                    raise Unsupported("Exact selected and unrelated file-open observation unavailable.")
                def drain_reads():
                    counts={watched_a:0,watched_b:0}
                    while True:
                        try:data=os.read(watch_fd,64*1024)
                        except BlockingIOError:return counts
                        offset=0
                        while offset<len(data):
                            wd,mask,cookie,length=struct.unpack_from("iIII",data,offset)
                            if wd not in counts or not mask&0x21:
                                raise Failed("Kernel watch lost its exact disposable source.")
                            counts[wd]+=1
                            offset+=16+length
                ui.activate(process,window,keyboard,"Settings")
                ui.wait(process,lambda:ui.find(ui.document(window),"Workspace settings",{"heading"}),
                        "Ordinary Settings did not open from selected sources.")
                ui.wait(process,lambda:exact_review_text("B/Plan.md"),
                        "Settings did not identify the exact selected relative source.")
                ui.activate(process,window,keyboard,"Authorize this local source")
                ui.wait(process,lambda:ui.button(window,"Queue local refresh",enabled=True),"Explicit local authorization failed.")
                grant_reads=drain_reads()
                if grant_reads[watched_b]==0 or grant_reads[watched_a]!=0:
                    raise Failed("Authorization did not open only its exact selected baseline.")
                ui.activate(process,window,keyboard,"Queue local refresh")
                ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"Local refresh was not queued.")
                if any(drain_reads().values()):raise Failed("Queue itself opened a file.")
                ui.activate(process,window,keyboard,"Run queued refresh")
                ui.wait(process,lambda:exact_review_text("Refresh reads attempted: 1"),"Positive real refresh count missing.")
                read_counts=drain_reads()
                if read_counts[watched_b]==0 or read_counts[watched_a]!=0:
                    raise Failed("Queued refresh failed exact positive local-read control.")
                ui.activate(process,window,keyboard,"Queue local refresh")
                ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"Second local refresh was not queued.")
                if any(drain_reads().values()):raise Failed("Second queue itself opened a file.")
                source.write_bytes(b"Changed selected source after queue.\r\n")
                drain_reads() # Test fixture edit is not an application fetch.
                saved_evidence=(workspace/"evidence-v1.sqlite3").read_bytes()
                ui.activate(process,window,keyboard,"Revoke local source access")
                recovery="Local access revoked. Queued work was cancelled. To refresh again, discover and keep the source again, then grant access here."
                ui.wait(process,lambda:ui.has_status(window,recovery),"Clear recovery instructions were not exposed.")
                ui.wait(process,lambda:exact_review_text("Refresh reads attempted: 1"),"Revocation changed the actual fetch counter.")
                if (ui.button(window,"Run queued refresh",enabled=True) is not None
                    or ui.button(window,"Authorize this local source",enabled=True) is not None
                    or any(drain_reads().values())):
                    raise Failed("Revocation retained queue, grant or actually reopened a source.")
                def focused_access():
                    node=ui.find(ui.document(window),"Local source access",{"heading"})
                    if node is not None:
                        node.clearCache()
                        if ui.has(node,api.STATE_FOCUSED):return node
                    return None
                ui.wait(process,focused_access,"Revocation did not restore native heading focus.")
                # Fresh explicit reselection after revoke. Restore only the
                # disposable fixture's original bytes, never the product DB.
                source.write_bytes(expected_sources["B/Plan.md"])
                drain_reads()
                keyboard.key("Escape")
                ui.activate(process,window,keyboard,"Product")
                trigger="Preview another folder" if ui.button(window,"Preview another folder",enabled=True) else "Preview a source folder"
                stage_in_product(trigger)
                keep("B/Plan.md")
                if retained_snapshot()!=receipts:
                    raise Failed("Fresh local re-selection changed retained history.")
                drain_reads() # Explicit staged review was allowed.
                ui.activate(process,window,keyboard,"Settings")
                ui.wait(process,lambda:exact_review_text("B/Plan.md"),"Fresh local connector selection was not exposed.")
                short_started=time.monotonic()
                ui.activate(process,window,keyboard,"Authorize for one minute")
                ui.wait(process,lambda:ui.button(window,"Queue local refresh",enabled=True),"Explicit one-minute authorization failed.")
                probe_reads=drain_reads()
                if probe_reads[watched_b]==0 or probe_reads[watched_a]!=0:
                    raise Failed("Short grant did not probe only the exact selected source.")
                def timestamps():
                    doc=ui.document(window)
                    values=set()
                    if doc is None:return None
                    for node in ui.nodes(doc):
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        for value in (ui.label(node),):
                            if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",value):
                                values.add(value)
                        try:
                            value=ui.value(node).strip()
                            if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z",value):values.add(value)
                        except Unsupported:pass
                    if len(values)!=2:return None
                    from datetime import datetime
                    dates=sorted(datetime.fromisoformat(value) for value in values)
                    return tuple(sorted(values)) if 59<=(dates[1]-dates[0]).total_seconds()<=60 else None
                # WebKit exposes HTML <dd> as definition / description
                # value rather than paragraph. Read that exact semantic node
                # (or exact leaf text), not an unrelated status, and do it
                # before scanning all timestamps within the short live grant.
                def local_health(expected):
                    doc=ui.document(window)
                    if doc is None:return None
                    roles={"definition","description value","paragraph","text","static","label"}
                    for node in ui.nodes(doc):
                        role=node.getRoleName()
                        if role not in roles:continue
                        node.clearCache()
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        if ui.label(node)==expected:return node
                        try:value=ui.value(node).strip()
                        except Unsupported:value=""
                        if value==expected:return node
                        if role in {"definition","description value"}:
                            words=[]
                            for leaf in ui.nodes(node):
                                if leaf==node or leaf.getChildCount()!=0 or not ui.has(leaf,api.STATE_VISIBLE):continue
                                try:words.append(ui.value(leaf))
                                except Unsupported:words.append(ui.label(leaf))
                            if " ".join(" ".join(words).split())==expected:return node
                    return None
                try:
                    current_health=ui.wait(process,lambda:local_health("Last local check succeeded · not live monitoring"),
                        "Local health did not separate a successful check from live monitoring.")
                except Failed:
                    print("Short grant health diagnostic: elapsed_ms="
                          +str(int((time.monotonic()-short_started)*1000))
                          +"; queue_enabled="+str(ui.button(window,"Queue local refresh",enabled=True) is not None)
                          +"; expired="+str(bool(ui.has_status(window,"Permission expired. Queued work was cancelled. Select and keep the source again before granting another local read.")))
                          +"; not_current="+str(local_health("Not current") is not None),flush=True)
                    raise
                print("Short grant health: role="+current_health.getRoleName()
                      +"; visible="+str(ui.has(current_health,api.STATE_VISIBLE))
                      +"; showing="+str(ui.has(current_health,api.STATE_SHOWING))
                      +"; elapsed_ms="+str(int((time.monotonic()-short_started)*1000)),flush=True)
                stamps=ui.wait(process,timestamps,"Last successful probe and real one-minute UTC expiry were not exposed.")
                ui.activate(process,window,keyboard,"Queue local refresh")
                ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"Expiring local refresh was not queued.")
                if any(drain_reads().values()):raise Failed("Queue opened a source before expiry.")
                source.write_bytes(b"Changed in expiring queued source.\r\n");drain_reads()
                expiry_evidence=(workspace/"evidence-v1.sqlite3").read_bytes()
                # Actual elapsed time, no clock hook. The UI's one status-only
                # deadline recheck must remove health and action before any tick.
                expiry_message="Permission expired. Queued work was cancelled. Select and keep the source again before granting another local read."
                ui.wait(process,lambda:ui.has_status(window,expiry_message),"Ordinary short grant did not expire in real time.",seconds=72)
                ui.wait(process,lambda:local_health("Not current"),"Expired source still displayed current health.")
                if (timestamps()!=stamps or any(drain_reads().values()) or
                    ui.button(window,"Run queued refresh",enabled=True) is not None or
                    ui.button(window,"Authorize for one minute",enabled=True) is not None):
                    raise Failed("Expired source changed its historical timestamp, reopened or retained grant actions.")
                ui.activate(process,window,keyboard,"Check access status")
                ui.wait(process,lambda:ui.has_status(window,expiry_message),"Explicit expiry status recheck failed.")
                if any(drain_reads().values()) or (workspace/"evidence-v1.sqlite3").read_bytes()!=expiry_evidence:
                    raise Failed("Expiry status recheck reopened source or changed evidence.")
                keyboard.key("Escape")
                ui.activate(process,window,keyboard,"Home")
                ui.activate(process,window,keyboard,"Open decision draft")
                for label,value in FIELDS.items():
                    ui.fill(process,window,keyboard,label,value)
                ui.activate(process,window,keyboard,"Save draft")
                ui.wait(process,lambda:ui.button(window,"Review saved case",enabled=True),
                        "Unrelated ordinary draft could not save after revocation.")
                if any(drain_reads().values()) or (workspace/"evidence-v1.sqlite3").read_bytes()!=saved_evidence:
                    raise Failed("Unrelated local save reopened revoked sources or changed evidence.")
                import sqlite3,json
                from contextlib import closing
                with closing(sqlite3.connect((workspace/"drafts-v1.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
                    row=db.execute("SELECT r.body FROM draft_heads h JOIN draft_revisions r ON r.product=h.product AND r.draft=h.draft AND r.revision=h.revision").fetchone()
                if row is None or json.loads(row[0])["title"]!=FIELDS["Decision title"]:
                    raise Failed("The unrelated draft save was not durably recorded.")
            finally:
                os.close(watch_fd)
            if retained_snapshot()!=receipts:
                raise Failed("Revocation or unrelated save changed retained historical wording.")
            print("PRODUCTBRAIN_ORDINARY_LOCAL_CONNECTOR_REVOKE_PASS",flush=True)
            evidence_read_both(process,window,keyboard,receipts)
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:
                raise Failed("Normal Quit after discovery returned an error.")
        if staged_snapshot(4,retained=True)!=complete or retained_snapshot()!=receipts:
            raise Failed("Cold staged and retained stores did not preserve exact sources after normal Quit.")
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Settings")
            ui.wait(process,lambda:ui.has_status(window,"No local source has been selected for refresh. Discover and keep a copy, then return here."),
                    "Cold restart resurrected prior local connector authority.")
            if ui.button(window,"Run queued refresh",enabled=True) is not None or ui.button(window,"Authorize for one minute",enabled=True) is not None:
                raise Failed("Cold restart exposed prior source grant or queue.")
            keyboard.key("Escape")
            evidence_read_both(process,window,keyboard,receipts)
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:
                raise Failed("Normal Quit after cold retained source reads returned an error.")
        if retained_snapshot()!=receipts:
            raise Failed("Cold reading changed retained source identities or receipt bytes.")
        # The original discovery witness is complete before any approval exists.
        # Reuse only its own disposable profile and exact native-kept sources.
        # No fixture route, direct DB write, or inherited authority.
        if watch_engine is not None:
            import ctypes,struct,sqlite3
            from contextlib import closing
            from datetime import datetime,timezone
            from uuid import uuid4
            import base64
            paths=Path(__file__).resolve().parents[1]
            sys.path.insert(0,str(paths))
            sys.path.insert(0,str(paths/"tests"))
            from test_approval_owner_ipc import owner
            owned_runtime=runtime/"productbrain"
            if (watch_engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
                    or not watch_engine.is_file() or owned_runtime.is_symlink()):
                raise Failed("Exact packaged owner is required for the separate linked watch witness.")
            source=selected/"B/Plan.md"
            other=selected/"A/Plan.md"
            source.write_bytes(expected_sources["B/Plan.md"])
            original_ref=receipts[0][2]+"#text"
            sibling_ref=receipts[1][2]+"#text"
            if not missed_local_watch:
                # Ordinary owner settings, not a fixture flag. A real queued
                # source is revoked before any content read; a fresh packaged
                # owner confirms the persisted restriction and exact citations.
                with launched(binary,cwd) as process:
                    window,keyboard=enter(ui,process)
                    ui.activate(process,window,keyboard,"Product")
                    trigger="Preview another folder" if ui.button(window,"Preview another folder",enabled=True) else "Preview a source folder"
                    stage_in_product(trigger)
                    keep("B/Plan.md")
                    if retained_snapshot()!=receipts:
                        raise Failed("Fresh source selection changed the original retained rows.")
                    ui.activate(process,window,keyboard,"Settings")
                    ui.wait(process,lambda:ui.button(window,"Authorize this local source",enabled=True),
                            "The exact selected source could not be granted.")
                    ui.activate(process,window,keyboard,"Authorize this local source")
                    ui.wait(process,lambda:ui.button(window,"Queue local refresh",enabled=True),
                            "Source permission was not active.")
                    ui.activate(process,window,keyboard,"Queue local refresh")
                    ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),
                            "No real local refresh was queued.")
                    # Cancel the first review. It must not alter the queue or
                    # persist a policy. The second confirmation is deliberate.
                    prior=(workspace/"evidence-v1.sqlite3").read_bytes()
                    ui.activate(process,window,keyboard,"Pause new evidence")
                    ui.wait(process,lambda:ui.button(window,"Confirm pause new evidence",enabled=True),
                            "Explicit ingestion confirmation missing.")
                    ui.activate(process,window,keyboard,"Cancel")
                    ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),
                            "Cancel changed the existing queued refresh.")
                    if (workspace/"evidence-v1.sqlite3").read_bytes()!=prior:
                        raise Failed("Cancel wrote a new ingestion policy.")
                    source.write_bytes(b"Changed after queue; no content should be opened.\r\n")
                    read_fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
                    if read_fd<0:raise Unsupported("Selected content-read observation unavailable.")
                    try:
                        wd_b=libc.inotify_add_watch(read_fd,os.fsencode(source),0x20|0x1)
                        wd_a=libc.inotify_add_watch(read_fd,os.fsencode(other),0x20|0x1)
                        if wd_a<0 or wd_b<0 or wd_a==wd_b:
                            raise Unsupported("Exact selected/unrelated open observation unavailable.")
                        ui.activate(process,window,keyboard,"Pause new evidence")
                        ui.activate(process,window,keyboard,"Confirm pause new evidence")
                        ui.wait(process,lambda:ui.has_status(window,"Pause confirmed. Queued reads and prior local permissions cannot resume."),
                                "Owner-confirmed ingestion pause did not succeed.")
                        if (ui.button(window,"Run queued refresh",enabled=True) is not None
                                or ui.button(window,"Authorize this local source",enabled=True) is not None):
                            raise Failed("Paused ingestion retained source grant or queue actions.")
                        try: events=os.read(read_fd,64*1024)
                        except BlockingIOError: events=b""
                        if events:
                            raise Failed("Pause opened a selected or unrelated disposable source.")
                    finally:
                        os.close(read_fd)
                    keyboard.key("Escape")
                    evidence_read_both(process,window,keyboard,receipts)
                    ui.activate(process,window,keyboard,"Quit")
                    if process.wait(timeout=9)!=0:raise Failed("Quit after ingestion pause failed.")
                if retained_snapshot()!=receipts:
                    raise Failed("Pausing changed immutable retained history.")
                with owner(workspace,owned_runtime) as send:
                    paused=send("read_ingestion_policy",{})
                    if paused!={"state":"ingestion_policy","product":receipts[0][0],"generation":1,"paused":True}:
                        raise Failed("The explicit pause did not survive a fresh packaged owner.")
                    denied={"caption":"Must not keep.md","bytes":base64.b64encode(b"New bytes.").decode(),"replaces":original_ref}
                    if send("add_evidence",denied)!={"state":"ingestion_paused"}:
                        raise Failed("Direct authenticated owner attachment bypassed persisted pause.")
                    if send("discover_preview",{"path":str(selected)})!={"state":"ingestion_paused"}:
                        raise Failed("Direct native discovery bypassed persisted pause.")
                    raw=send("read_evidence",{"reference":original_ref,"start_line":None,"end_line":None})
                    if raw.get("state")!="passage" or base64.b64decode(raw["passage"]["bytes"])!=receipts[0][4]:
                        raise Failed("Paused owner lost the exact immutable retained evidence.")
                    from engine.python.workspace_ipc import LocalPeerError
                    change={"product":receipts[0][0],"generation":1,"choice":"resume_new_ingestion"}
                    try:send("change_ingestion_policy",change,authenticated=False)
                    except (LocalPeerError,ConnectionError):pass
                    else:raise Failed("An unauthenticated caller changed the ingestion policy.")
                    if send("read_ingestion_policy",{})!=paused:
                        raise Failed("Denied owner operation changed the pause.")
                with launched(binary,cwd) as process:
                    window,keyboard=enter(ui,process)
                    ui.activate(process,window,keyboard,"Settings")
                    ui.wait(process,lambda:ui.button(window,"Resume new evidence",enabled=True),
                            "Cold ordinary Settings did not expose the persistent pause.")
                    ui.activate(process,window,keyboard,"Resume new evidence")
                    ui.activate(process,window,keyboard,"Confirm resume new evidence")
                    ui.wait(process,lambda:ui.has_status(window,"Resume confirmed. Previous local read permissions were not restored."),
                            "Explicit resume was not confirmed.")
                    ui.wait(process,lambda:ui.has_status(window,"No local source has been selected for refresh. Discover and keep a copy, then return here."),
                            "Resume resurrected prior local source permission.")
                    keyboard.key("Escape")
                    evidence_read_both(process,window,keyboard,receipts)
                    ui.activate(process,window,keyboard,"Quit")
                    if process.wait(timeout=9)!=0:raise Failed("Quit after ingestion resume failed.")
                with owner(workspace,owned_runtime) as send:
                    if send("read_ingestion_policy",{})!={**paused,"generation":2,"paused":False}:
                        raise Failed("Resume did not persist the exact successor policy.")
                    if send("change_ingestion_policy",change)!={"state":"ingestion_policy_stale"}:
                        raise Failed("Stale resume confirmation was accepted.")
                if retained_snapshot()!=receipts:
                    raise Failed("Resume or cold exact reads changed immutable history.")
                source.write_bytes(expected_sources["B/Plan.md"])
                print("PRODUCTBRAIN_ORDINARY_INGESTION_PAUSE_PASS",flush=True)
            with owner(workspace,owned_runtime) as send:
                old=send("read_draft",None)["record"]
                linked={"id":old["body"]["active_case"],"name":"Guest comment decision",
                        "condition":"Next guest invite","outcome":"Guest comments without a paid seat."}
                sibling={"id":uuid4().hex,"name":"Paid editor decision",
                         "condition":"Existing paid editor","outcome":"Existing editors retain access."}
                saved=send("save_draft",{"revision":old["revision"],"body":{
                    "title":"Scoped local source decisions","active_case":linked["id"],"cases":[linked,sibling]}})
                if saved.get("state")!="saved":
                    raise Failed("Could not save the two exact disposable cases through the installed owner.")
                saved=send("read_draft",None)["record"]
                def approve(case,ref):
                    selection={"product":saved["product"],"case_id":case["id"],"draft":saved["draft"],
                        "draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                        "locators":[{"reference":ref,"start_line":None,"end_line":None}],
                        "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                            "protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},
                            "questions":{"state":"unknown","items":[]},"effective_from":"2020-01-01T00:00:00Z",
                            "effective_end":{"state":"open"}}}
                    review=send("prepare_baseline",selection)
                    if review.get("state")!="review_required":
                        raise Failed("Exact local scope did not provide an owner review.")
                    result=send("approve_baseline",{**selection,"choice":"approve_selected",
                        "attempt":uuid4().hex,"review_digest":review["review_digest"]})
                    if result.get("state")!="recorded":raise Failed("Independent disposable approval failed.")
                    return result
                first=approve(linked,original_ref)
                unrelated=approve(sibling,sibling_ref)
            stores=[workspace/name for name in ("drafts-v1.sqlite3","local-approvals-v1.sqlite3","evidence-v1.sqlite3")]
            def bytes_of_stores():
                if any(path.is_symlink() or not path.is_file() for path in stores):
                    raise Failed("Exact private owner store unavailable.")
                return tuple(path.read_bytes() for path in stores)
            def revisions():
                with closing(sqlite3.connect(stores[2].as_uri()+"?mode=ro",uri=True)) as db:
                    return db.execute("SELECT product,source_id,revision,raw FROM evidence_revisions ORDER BY revision").fetchall()
            def verify_correction(raw):
                rows=revisions()
                extra=[row for row in rows if row not in previous_rows]
                if len(rows)!=len(previous_rows)+1 or len(extra)!=1 or extra[0][:2]!=receipts[0][:2] or extra[0][3]!=raw:
                    raise Failed("Local refresh did not retain exactly one successor for the selected source.")
                new_ref=extra[0][2]+"#text"
                with closing(sqlite3.connect(stores[2].as_uri()+"?mode=ro",uri=True)) as db:
                    prior=db.execute("SELECT prior FROM explicit_evidence_revisions WHERE product=? AND revision=?",
                        (saved["product"],extra[0][2])).fetchall()
                if prior!=[(original_ref,)]:raise Failed("Exact source correction lineage missing.")
                return new_ref
            def select_current():
                ui.activate(process,window,keyboard,"Product")
                trigger="Preview another folder" if ui.button(window,"Preview another folder",enabled=True) else "Preview a source folder"
                stage_in_product(trigger)
                keep("B/Plan.md")
            libc=ctypes.CDLL(None,use_errno=True)
            read_fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
            if read_fd<0:raise Unsupported("Selected file content-read observation unavailable.")
            try:
                watched_b=libc.inotify_add_watch(read_fd,os.fsencode(source),0x1)
                watched_a=libc.inotify_add_watch(read_fd,os.fsencode(other),0x1)
                if watched_b<0 or watched_a<0 or watched_a==watched_b:
                    raise Unsupported("Exact selected/unrelated file access observation unavailable.")
                def reads():
                    counts={watched_b:0,watched_a:0}
                    while True:
                        try:data=os.read(read_fd,64*1024)
                        except BlockingIOError:return counts
                        offset=0
                        while offset<len(data):
                            wd,mask,cookie,length=struct.unpack_from("iIII",data,offset)
                            if wd not in counts or not mask&1:raise Failed("Exact file-access observation lost.")
                            counts[wd]+=1
                            offset+=16+length
                def owner_watches(proc):
                    # Read only metadata from this fresh unmarked hosted owner.
                    # The rendezvous key is neither retained nor printed.
                    import json
                    record=workspace/".productbrain.owner.json"
                    info=record.lstat();root_info=workspace.stat()
                    if (record.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid()
                            or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or info.st_size>512):
                        raise Failed("Missed-event owner identity record untrusted.")
                    with os.fdopen(os.open(record,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC),"rb") as file:
                        opened=os.fstat(file.fileno())
                        identity=lambda value:(value.st_dev,value.st_ino,value.st_mode,value.st_uid,value.st_nlink,value.st_size)
                        if identity(opened)!=identity(info):
                            raise Failed("Missed-event owner identity record changed before open.")
                        payload=file.read(513)
                        if len(payload)!=info.st_size or identity(os.fstat(file.fileno()))!=identity(info) or identity(record.lstat())!=identity(info):
                            raise Failed("Missed-event owner identity record changed during read.")
                        peer=json.loads(payload)
                    pid=peer.get("pid")
                    if (type(pid) is not int or pid<=1 or peer.get("workspace")!=f"{root_info.st_dev:x}:{root_info.st_ino:x}"
                            or not re.fullmatch(r"[0-9a-f]{32}",peer.get("incarnation",""))):
                        raise Failed("Missed-event owner identity does not bind this workspace.")
                    def proc_stat(number):
                        raw=(Path("/proc")/str(number)/"stat").read_text()
                        fields=raw[raw.rfind(")")+2:].split()
                        return int(fields[1]),fields[19]
                    start=proc_stat(pid)[1];ancestor=pid
                    for _ in range(4):
                        if ancestor==proc.pid:break
                        if ancestor<=1:raise Failed("Missed-event owner is not our launched app descendant.")
                        ancestor=proc_stat(ancestor)[0]
                    else:raise Failed("Missed-event owner ancestry unavailable.")
                    procdir=Path("/proc")/str(pid)
                    if procdir.stat().st_uid!=os.geteuid():raise Failed("Missed-event owner uid differs.")
                    rows=[]
                    for fd in (procdir/"fdinfo").iterdir():
                        try:data=fd.read_text()
                        except FileNotFoundError:continue
                        rows.extend(kernel_leaf_watch_rows(data))
                    if proc_stat(pid)[1]!=start or proc.poll() is not None:
                        raise Failed("Missed-event owner identity changed during metadata inspection.")
                    return (pid,start,peer["incarnation"]),tuple(rows)
                def watch_key(path):
                    info=path.lstat()
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid():
                        raise Failed("Exact disposable selected leaf not regular and owned.")
                    return (info.st_ino,kernel_stat_device(info.st_dev))
                def replace_monitored(raw,forbidden):
                    nonlocal watched_b
                    # Monitor the new regular inode before rename: old watcher
                    # receives IN_IGNORED, final content access remains visible.
                    old=watched_b
                    temp_path=allocate_distinct_disposable_leaf(source.parent,raw,forbidden)
                    try:
                        new=libc.inotify_add_watch(read_fd,os.fsencode(temp_path),0x1)
                        if new<0 or new in (old,watched_a):raise Failed("New selected inode monitor unavailable.")
                        os.replace(temp_path,source)
                    finally:
                        if temp_path.exists():temp_path.unlink()
                    watched_b=new
                    return old
                def retired_reads(old):
                    # The tester's prior inode monitor is intentionally
                    # invalidated by atomic replacement. No access permitted.
                    ignored=False
                    while True:
                        try:data=os.read(read_fd,64*1024)
                        except BlockingIOError:break
                        offset=0
                        while offset<len(data):
                            wd,mask,cookie,length=struct.unpack_from("iIII",data,offset)
                            if mask&1 or wd!=old or mask!=0x8000 or length:
                                raise Failed("Atomic replacement opened source or lost exact monitor identity.")
                            ignored=True;offset+=16+length
                    if not ignored:raise Failed("Old exact source monitor was not invalidated.")
                with launched(binary,cwd) as process:
                    window,keyboard=enter(ui,process)
                    select_current()
                    baseline_bytes=bytes_of_stores()
                    previous_rows=revisions()
                    reads() # Owner explicitly inspected/kept source.
                    ui.activate(process,window,keyboard,"Settings")
                    ui.activate(process,window,keyboard,"Watch this local source for edits")
                    notice="Notifications active for this selected file. After initial verification, content is read only when you run a refresh."
                    ui.wait(process,lambda:ui.has_status(window,notice),"Explicit watch grant did not become active.")
                    initial_reads=reads()
                    if initial_reads[watched_b]==0 or initial_reads[watched_a]:
                        raise Failed("Watch authorization did not verify only the selected kept source.")
                    other.write_bytes(b"Unrelated disposable edit.\n")
                    # More than one UI metadata poll and debounce interval.
                    time.sleep(1.25)
                    if ui.button(window,"Run queued refresh",enabled=True) is not None or any(reads().values()):
                        raise Failed("An unrelated file change queued or read scoped work.")
                    corrected=b"Final selected change requires review.\r\n"
                    if missed_local_watch:
                        identity,registered=owner_watches(process)
                        original_inode=watch_key(source)
                        if registered.count((*original_inode,0xc0e))!=1:
                            raise Failed("Exact installed leaf listener was not identified.")
                        retired=replace_monitored(b"Intermediate selected change.\r\n",(original_inode,))
                        ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"First atomic replacement did not settle.")
                        retired_reads(retired)
                        actual,registered=owner_watches(process)
                        if actual!=identity or any(row[2]==0xc0e for row in registered):
                            raise Failed("Installed selected leaf listener did not disappear.")
                        intermediate_inode=watch_key(source)
                        # Bind the settled controls before changing the exact leaf.
                        # This keeps the transient waiting/disabled assertion within
                        # the same ordinary native Settings section.
                        observation=LocalWatchQueueObservation(ui,window)
                        keyboard.check()
                        retired=replace_monitored(corrected,(original_inode,intermediate_inode))
                        ui.wait(process,observation.waiting,"Missed leaf edit did not reopen settled metadata queue.",seconds=5)
                        keyboard.check()
                        ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"Missed leaf edit did not settle.")
                        retired_reads(retired)
                        actual,registered=owner_watches(process)
                        if actual!=identity:
                            raise Failed("The exact installed owner changed during the missed edit.")
                        if watch_key(source) in (original_inode,intermediate_inode):
                            raise Failed("The missed edit did not preserve three distinct disposable leaf identities.")
                        if any(row[2]==0xc0e for row in registered):
                            raise Failed("Missed edit unexpectedly had an active leaf notification registration.")
                    else:
                        source.write_bytes(b"Intermediate selected change.\r\n")
                        source.write_bytes(corrected)
                    ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"Two selected file edits did not coalesce into one ready action.")
                    ui.wait(process,lambda:exact_review_text("Refresh reads attempted: 0"),"Metadata-only watch changed the read counter.")
                    if any(reads().values()) or bytes_of_stores()!=baseline_bytes:
                        raise Failed("Automatic file hints read content or modified a store before explicit Run.")
                    ui.activate(process,window,keyboard,"Run queued refresh")
                    ui.wait(process,lambda:ui.has_status(window,"A changed source revision was kept as evidence. No product knowledge was approved."),
                            "Explicit changed revision did not complete.")
                    ui.wait(process,lambda:exact_review_text("Refresh reads attempted: 1"),"Coalesced change did not perform one content read.")
                    observed=reads()
                    if observed[watched_b]==0 or observed[watched_a]:
                        raise Failed("Explicit refresh did not read only the selected leaf.")
                    new_ref=verify_correction(corrected)
                    review_name="Staged local source change"
                    group_name=linked["name"]+" · "+linked["condition"]
                    def named_visible(root,name,roles):
                        if root is None:return []
                        return [item for item in ui.nodes(root) if ui.label(item)==name
                                and item.getRoleName() in roles and ui.has(item,api.STATE_VISIBLE)]
                    region_roles={"landmark","region","section","panel"}
                    group_roles={"group","grouping","panel","section","landmark","region"}
                    def scoped_review():
                        doc=ui.document(window)
                        regions=named_visible(doc,review_name,region_roles)
                        if len(regions)!=1:return None
                        region=regions[0]
                        if not exact_review_text("Exact linked decisions that need review:",scope=region):return None
                        rows=[item for item in ui.nodes(region) if item.getRoleName()=="list item"
                              and ui.has(item,api.STATE_VISIBLE)]
                        if len(rows)!=1:return None
                        groups=named_visible(rows[0],group_name,group_roles)
                        if len(groups)!=1:return None
                        group=groups[0]
                        # A semantic group alone is insufficient: its actual
                        # visible heading and condition must both be present.
                        if len(named_visible(group,linked["name"],{"heading"}))!=1:return None
                        if not exact_review_text(linked["condition"],scope=group):return None
                        return region
                    try:
                        reviewed=ui.wait(process,scoped_review,"Exact linked case name and condition not shown in one scoped review.")
                    except Failed:
                        doc=ui.document(window)
                        def counts(root,name):
                            result={}
                            if root is not None:
                                for item in ui.nodes(root):
                                    if ui.label(item)==name and ui.has(item,api.STATE_VISIBLE):
                                        role=item.getRoleName();result[role]=result.get(role,0)+1
                            return result
                        regions=named_visible(doc,review_name,region_roles)
                        region=regions[0] if len(regions)==1 else None
                        rows=[item for item in ui.nodes(region) if item.getRoleName()=="list item"
                              and ui.has(item,api.STATE_VISIBLE)] if region is not None else []
                        print("Linked watch review diagnostic:"
                              f" region_name_roles={counts(doc,review_name)}"
                              f" row_count={len(rows)}"
                              f" group_name_roles={counts(region,group_name)}"
                              f" case_name_roles={counts(region,linked['name'])}"
                              f" condition_visible={bool(region is not None and exact_review_text(linked['condition'],scope=region))}"
                              f" linked_review_visible={bool(region is not None and exact_review_text('Exact linked decisions that need review:',scope=region))}"
                              f" no_link_visible={bool(region is not None and exact_review_text('No linked decision was verified for this revision.',scope=region))}"
                              f" unrelated_name_roles={counts(region,sibling['name'])}",flush=True)
                        raise
                    # Both same-caption sources and independently approved cases
                    # remain distinct; neither unrelated heading nor condition
                    # may appear in the scoped review.
                    if (named_visible(reviewed,sibling["name"],{"heading"})
                            or exact_review_text(sibling["condition"],scope=reviewed)
                            or bytes_of_stores()[:2]!=baseline_bytes[:2]):
                        raise Failed("Scoped local refresh included unrelated case or changed owner records.")
                    keyboard.key("Escape")
                    ui.activate(process,window,keyboard,"Home")
                    ui.wait(process,lambda:exact_review_text("A cited source has a linked correction. Review whether it changes this decision."),
                            "Ordinary Home did not reopen the exact linked decision.")
                    ui.activate(process,window,keyboard,"Review in Product")
                    ui.wait(process,lambda:ui.has_status(window,"The selected case’s approved decision needs review."),
                            "Ordinary Product did not expose the scoped review.")
                    evidence_after=bytes_of_stores()
                    ui.activate(process,window,keyboard,"Settings")
                    source.write_bytes(b"Queued changed wording must not be read.\r\n")
                    ui.wait(process,lambda:ui.button(window,"Run queued refresh",enabled=True),"Second local edit did not queue.")
                    ui.activate(process,window,keyboard,"Revoke local source access")
                    ui.wait(process,lambda:ui.has_status(window,"Local access revoked. Queued work was cancelled. To refresh again, discover and keep the source again, then grant access here."),
                            "Explicit revocation did not cancel queued notification work.")
                    if any(reads().values()) or bytes_of_stores()!=evidence_after or ui.button(window,"Run queued refresh",enabled=True):
                        raise Failed("Revoked queued watcher read, wrote or retained a Run action.")
                    keyboard.key("Escape")
                    ui.activate(process,window,keyboard,"Quit")
                    if process.wait(timeout=9)!=0:raise Failed("Normal Quit after linked watch failed.")
            finally:
                os.close(read_fd)
            with owner(workspace,owned_runtime) as send:
                now=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
                def current(case):
                    return send("read_baseline",{"product":saved["product"],"case_id":case["id"],
                        "recorded_at":now,"effective_at":now})
                if (current(linked)!={"state":"needs_review"} or current(sibling).get("receipt")!=unrelated["receipt"]
                        or send("read_draft",None)["record"]!=saved):
                    raise Failed("Cold exact owner read did not preserve the scoped review and independent approval.")
                for ref,raw in ((original_ref,receipts[0][4]),(sibling_ref,receipts[1][4]),(new_ref,corrected)):
                    read=send("read_evidence",{"reference":ref,"start_line":None,"end_line":None})
                    if base64.b64decode(read["passage"]["bytes"],validate=True)!=raw:
                        raise Failed("Cold exact source read did not preserve bytes.")
            source.write_bytes(corrected)
            other.write_bytes(expected_sources["A/Plan.md"])
            expected_sources["B/Plan.md"]=corrected
            with launched(binary,cwd) as process:
                window,keyboard=enter(ui,process)
                ui.activate(process,window,keyboard,"Settings")
                ui.wait(process,lambda:ui.has_status(window,"No local source has been selected for refresh. Discover and keep a copy, then return here."),
                        "Cold restart revived watcher permission.")
                keyboard.key("Escape")
                ui.activate(process,window,keyboard,"Home")
                ui.wait(process,lambda:exact_review_text("A cited source has a linked correction. Review whether it changes this decision."),
                        "Cold Home lost the scoped correction.")
                select_current()
                if verify_correction(corrected)!=new_ref:
                    raise Failed("Explicit reselection did not reuse current exact corrected revision.")
                with closing(sqlite3.connect(stores[2].as_uri()+"?mode=ro",uri=True)) as db:
                    mapping=db.execute("SELECT origin FROM retained_discovery_evidence WHERE product=? AND revision=?",
                        (saved["product"],new_ref.removesuffix("#text"))).fetchall()
                if mapping!=[(receipts[0][6],)]:raise Failed("Current correction retained mapping had wrong origin.")
                ui.activate(process,window,keyboard,"Settings")
                ui.activate(process,window,keyboard,"Authorize this local source")
                ui.wait(process,lambda:ui.button(window,"Queue local refresh",enabled=True),"Re-selected correction did not allow explicit local read.")
                ui.activate(process,window,keyboard,"Queue local refresh")
                ui.activate(process,window,keyboard,"Run queued refresh")
                ui.wait(process,lambda:exact_review_text("Refresh reads attempted: 1"),"Re-selected unchanged revision was not checked.")
                if verify_correction(corrected)!=new_ref or bytes_of_stores()[:2]!=baseline_bytes[:2]:
                    raise Failed("Unchanged reread duplicated evidence or modified owner approval.")
                ui.activate(process,window,keyboard,"Revoke local source access")
                keyboard.key("Escape")
                ui.activate(process,window,keyboard,"Quit")
                if process.wait(timeout=9)!=0:raise Failed("Normal Quit after re-selection failed.")
            if verify_correction(corrected)!=new_ref or bytes_of_stores()[:2]!=baseline_bytes[:2]:
                raise Failed("Cold re-selection changed exact history.")
            print("PRODUCTBRAIN_ORDINARY_LINKED_LOCAL_WATCH_PASS",flush=True)
            if missed_local_watch:
                print("PRODUCTBRAIN_ORDINARY_MISSED_LOCAL_WATCH_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_LOCAL_CONNECTOR_EXPIRY_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_DISCOVERY_RETAINED_PAIR_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_DISCOVERY_PICKER_PASS",flush=True)


def qualify_product_case_understanding(api,bus_error,binary,cwd,engine):
    """Distinct ordinary owner approvals in an isolated native profile."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from hashlib import sha256
    import stat
    from test_approval_owner_ipc import owner
    from engine.python.workspace_ipc import LocalPeerError
    parent_profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent_profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent_profile!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent_profile/".productbrain-draft-smoke").exists()):
        raise Failed("Product understanding requires the exact unmarked hosted owner profile.")
    def parent_snapshot():
        paths=tuple(sorted(parent_workspace.glob("*.sqlite3")))
        required={"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}
        if not required<=set(path.name for path in paths) or any(path.is_symlink() or not path.is_file() for path in paths):
            raise Failed("Independent understanding requires the exact parent journal inventory.")
        return {path.name:path.read_bytes() for path in paths}
    parent_before=parent_snapshot()
    with TemporaryDirectory(prefix="pbu-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),
             ("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:
            raise Failed("Distinct overview profile requires a bounded private runtime path.")
        env={**os.environ,**xdg}
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0 or (workspace/"local-approvals-v1.sqlite3").exists():
                raise Failed("Distinct overview witness inherited approval authority.")
            ids=[initial["body"]["active_case"],uuid4().hex,uuid4().hex,uuid4().hex]
            rows=[
                {"id":ids[0],"name":"Guest overview case","condition":"New guest invitation","outcome":"Comment without another paid seat"},
                {"id":ids[1],"name":"Team overview case","condition":"Team owner invitation","outcome":"Keep editing access"},
                {"id":ids[2],"name":"Historical overview case","condition":"Earlier invitation","outcome":"Read only"},
                {"id":ids[3],"name":"Unconfirmed overview case","condition":"Unknown eligibility","outcome":"Unapproved proposal"}]
            body={"title":"Independent product understanding","active_case":ids[0],"cases":rows}
            saved=send("save_draft",{"revision":0,"body":body})
            if saved.get("state")!="saved":raise Failed("Overview owner setup draft did not save.")
            refs=[];receipts=[]
            for i,row in enumerate(rows[:3]):
                caption=["Overview Guest.md","Overview Team.md","Overview Prior.md"][i]
                raw=("Exact owner note.\r\n"+row["outcome"]+".\r\n").encode("ascii")
                ref=send("add_evidence",{"caption":caption,"bytes":b64encode(raw).decode("ascii"),"replaces":None})["reference"]
                refs.append(ref)
                request={"product":saved["product"],"case_id":row["id"],"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                         "locators":[{"reference":ref,"start_line":2,"end_line":2}],"metadata":{
                         "conditions":[{"condition":row["condition"]}],"outcome":row["outcome"],
                         "protections":{"state":"recorded","items":["Existing paid editors retain access"]},
                         "exclusions":{"state":"none","items":[]},"questions":{"state":"recorded","items":["Earlier invitation eligibility unresolved"]},
                         "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                reviewed=send("prepare_baseline",request)
                if reviewed.get("state")!="review_required":raise Failed("Independent overview approval was not prepared.")
                receipt=send("approve_baseline",{**request,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":reviewed["review_digest"]})
                if receipt.get("state")!="recorded":raise Failed("Independent overview approval was not recorded.")
                receipts.append(receipt["receipt"])
            if send("add_evidence",{"caption":"Overview Prior.md","bytes":b64encode(b"Prior wording needs review.\r\n").decode("ascii"),"replaces":refs[2]}).get("state")!="added":
                raise Failed("Explicit correction for stale overview case was not retained.")
            query={"scope":"current-case-understanding","request":uuid4().hex}
            checked=send("read_overview",query)
            if checked.get("state")!="case_understanding" or checked.get("product")!=saved["product"]:
                raise Failed("Ordinary exact-scoped case understanding was unavailable.")
            by_id={r["case_id"]:r for r in checked["rows"]}
            if ([by_id[i]["state"] for i in ids]!=["approved","approved","needs_review","unknown"]
                    or by_id[ids[0]]["receipt"]!=receipts[0] or by_id[ids[1]]["receipt"]!=receipts[1]
                    or by_id[ids[1]]["citations"][0]["reference"]!=refs[1]
                    or by_id[ids[1]]["citations"][0]["digest"]!=sha256(b"Keep editing access.\r\n").hexdigest()
                    or any("outcome" in by_id[i] or "citations" in by_id[i] for i in ids[2:])
                    or checked.get("purpose")!="not_recorded_in_view" or checked.get("goals")!="not_recorded_in_view"
                    or checked.get("features")!="not_recorded_in_view" or checked.get("measured_outcomes")!="not_checked"):
                raise Failed("Current scope mixed unapproved/stale wording or invented catalogue coverage.")
        paths=tuple(workspace/name for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"))
        before=tuple(path.read_bytes() for path in paths)
        ui=Desktop(api,bus_error)
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            def text(value,roles={"paragraph","text","static","label","heading"}):
                doc=ui.document(window)
                for node in ui.nodes(doc) if doc else ():
                    if node.getRoleName() not in roles or not ui.has(node,api.STATE_VISIBLE):continue
                    if ui.label(node)==value:return node
                    try:
                        if ui.value(node).strip()==value:return node
                    except Unsupported:pass
                return None
            def exact_citation(label,expected):
                document=ui.document(window)
                scoped=[n for n in ui.nodes(document) if ui.label(n)==label and ui.has(n,api.STATE_VISIBLE)] if document else []
                if len(scoped)!=1:return None
                def words(node):
                    try:return ui.value(node).strip()
                    except Unsupported:return ui.label(node).strip()
                region=scoped[0]
                if words(region)==expected:return region
                leaves=[words(node) for node in ui.nodes(region) if node!=region and node.getChildCount()==0 and ui.has(node,api.STATE_VISIBLE)]
                if " ".join(" ".join(leaves).split())==" ".join(expected.split()):return region
                return None
            def focus_exact_statement(expected,phase):
                def target():
                    region=exact_citation("Exact product statement text",expected)
                    if region is not None:
                        region.clearCache()
                        if all(ui.has(region,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):return region
                    return None
                region=ui.tab_to(process,window,keyboard,target,"Exact product statement text",required=True)
                def focused():
                    current=target()
                    if current is not None and current==region:
                        current.clearCache()
                        if ui.has(current,api.STATE_FOCUSED) and ui.has(current,api.STATE_SHOWING):return current
                    return None
                ui.wait(process,focused,"Exact retained statement quote was not focused and showing: "+phase)
            for expected in ("Product understanding","Team overview case","Keep editing access",
                             "Applies when: Team owner invitation","Earlier invitation eligibility unresolved",
                             "Historical overview case","This recorded decision needs review. Current approval wording is withheld.",
                             "Unconfirmed overview case","Saved draft only. No current approved outcome is established."):
                ui.wait(process,lambda:text(expected),"Native overview omitted exact independently scoped wording.")
            if text("Read only") or text("Unapproved proposal"):
                raise Failed("Overview rendered unapproved or stale behavior as current knowledge.")
            # Before the owner records purpose, goal, or feature membership,
            # these ordinary sections must show exact unknown/empty wording,
            # rather than an invented onboarding narrative.
            for empty in ("Not recorded.","Not recorded. No observed result established.",
                          "No reviewed feature membership recorded."):
                ui.wait(process,lambda: text(empty),"Ordinary empty product section did not remain explicitly unknown.")
            for opener_label in ("Record purpose","Record goal"):
                ui.wait(process,lambda:ui.button(window,opener_label,enabled=True),
                        "Ordinary unrecorded product intent unexpectedly lacked explicit owner action.")
            opener="Read source for Team overview case: Overview Team.md"
            ui.activate(process,window,keyboard,opener)
            ui.wait(process,lambda:text("Exact source for Team overview case",{"heading"}),"Exact citation reader unavailable.")
            def quote():
                doc=ui.document(window)
                for node in ui.nodes(doc) if doc else ():
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    try:
                        if ui.value(node).strip()=="Keep editing access.":return node
                    except Unsupported:
                        if ui.label(node)=="Keep editing access.":return node
                return None
            ui.wait(process,quote,"Exact approved source wording was not exposed.")
            keyboard.key("Escape")
            def returned():
                node=ui.button(window,opener,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):return node
                return None
            ui.wait(process,returned,"Returning from exact citation lost its keyboard opener.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Normal Quit after product understanding failed.")
        if tuple(path.read_bytes() for path in paths)!=before:
            raise Failed("Read-only product understanding changed saved knowledge, evidence, or approval.")
        with owner(workspace,runtime) as send:
            after=send("read_overview",query)
            if after!=checked:raise Failed("Cold product understanding changed exact receipt or source rows.")
            pin=send("read_evidence",{"reference":refs[1],"start_line":2,"end_line":2})
            if pin["passage"]["bytes"]!=b64encode(b"Keep editing access.\r\n").decode("ascii"):
                raise Failed("Cold approved original bytes were not exact.")
            # Join actual approved user scopes and two independent reports in
            # this same ordinary Product, not the earlier separate feature profile.
            feature_cases=[{"id":uuid4().hex,"name":"General guest commenting","condition":"Guest","outcome":"Guests may comment"},
                           {"id":uuid4().hex,"name":"Enterprise guest exception","condition":"Enterprise guest","outcome":"Enterprise approval is required"}]
            latest=send("read_draft",None)["record"]
            joined_body={**latest["body"],"cases":latest["body"]["cases"]+feature_cases}
            joined=send("save_draft",{"revision":latest["revision"],"body":joined_body})
            if joined.get("state")!="saved":raise Failed("Joined overview case setup failed.")
            feature_raw=(b"General guest comment policy.\r\nExisting editor stays.\r\n",b"Enterprise approval is required.\n",
                         b"Guest comment persisted in pilot.\r\n",b"Guest comment did not persist in pilot.\n")
            feature_refs=[]
            for name,raw in zip(("Overview general guest.md","Overview enterprise rule.md","Overview report A.md","Overview report B.md"),feature_raw,strict=True):
                result=send("add_evidence",{"caption":name,"bytes":b64encode(raw).decode("ascii"),"replaces":None})
                if result.get("state")!="added":raise Failed("Joined feature source retention failed.")
                feature_refs.append(result["reference"])
            endpoints=[]
            for idx,case in enumerate(feature_cases):
                req={"product":joined["product"],"case_id":case["id"],"draft":joined["draft"],"draft_revision":joined["revision"],"draft_receipt":joined["receipt"],
                     "locators":[{"reference":feature_refs[idx],"start_line":None,"end_line":None}],"metadata":{
                        "conditions":[{"role":"guest"} if idx==0 else {"role":"guest","plan":"enterprise"}],"outcome":case["outcome"],
                        "protections":{"state":"recorded","items":["Existing editor stays."]} if idx==0 else {"state":"none","items":[]},
                        "exclusions":{"state":"none","items":[]},"questions":{"state":"recorded","items":["Pilot comment results remain unresolved."]},
                        "effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                review=send("prepare_baseline",req)
                if review.get("state")!="review_required":raise Failed("Joined exact user scope review failed.")
                approval=send("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":review["review_digest"]})
                if approval.get("state")!="recorded":raise Failed("Joined user scope owner approval failed.")
                endpoints.append({"case_id":case["id"],"baseline_receipt":approval["receipt"]})
            membership={"product":joined["product"],"title":"Reviewed guest commenting",
                        "general":endpoints[0],"exception":endpoints[1],"reports":[
                        {"citation":{"reference":feature_refs[idx],"start_line":1,"end_line":1},"statement":wording,
                         "cohort":["pilot-guests"],"start":"2020-01-01T00:00:00Z","end":"2020-01-02T00:00:00Z",
                         "predicate":"comment-persisted","unit":"boolean","polarity":idx==2}
                        for idx,wording in ((2,"Comment succeeded"),(3,"Comment failed"))]}
            feature_path=workspace/"local-features-v1.sqlite3"
            feature_baseline_bytes=tuple(path.read_bytes() for path in paths)
            prepared=send("prepare_feature",membership)
            if (prepared.get("state")!="review_required" or feature_path.exists() or
                    prepared["selection"]["comparison"].get("state")!="open_question"):
                raise Failed("Joined feature review did not preserve the proposed conflict boundary.")
            feature_receipt=send("approve_feature",{**membership,"choice":"approve_feature_membership","attempt":uuid4().hex,"review_digest":prepared["review_digest"]})
            if feature_receipt.get("state")!="recorded":raise Failed("Joined feature membership approval failed.")
            feature_scope={"product":joined["product"],"feature":feature_receipt["feature"],"receipt":feature_receipt["receipt"]}
            feature_view=send("read_current_feature",feature_scope)
            feature_query={"scope":"current-feature-understanding","request":uuid4().hex}
            feature_summary=send("read_overview",feature_query)
            expected_scopes=["General case · role: guest","Scoped exception · plan: enterprise · role: guest"]
            expected_feature={"feature":feature_receipt["feature"],"receipt":feature_receipt["receipt"],"recorded_title":"Reviewed guest commenting",
                              "state":"current","reviewed_cases":2,"case_scopes":expected_scopes,"open_question":"conflicting_reports","promise":"unknown","measured_outcome":"not_checked"}
            joined_cases=send("read_overview",query)
            indexed={row["case_id"]:row for row in joined_cases.get("rows",[])}
            if (feature_summary.get("rows")!=[expected_feature] or feature_view.get("state")!="feature" or
                    feature_view.get("conflict",{}).get("policy_changed") is not False or
                    any(indexed[endpoint["case_id"]].get("receipt")!=endpoint["baseline_receipt"] for endpoint in endpoints) or
                    tuple(path.read_bytes() for path in paths)!=feature_baseline_bytes):
                raise Failed("Joined feature summary fabricated scope, policy, coverage or changed approved records.")
            feature_bytes=feature_path.read_bytes()
            intent_values=(b"Purpose: retain trusted decisions.\r\n",b"Goal: shorten time to a reviewed decision.\r\n")
            intent_refs=[]
            for caption,raw in zip(("Product Purpose.md","Product Goal.md"),intent_values,strict=True):
                added=send("add_evidence",{"caption":caption,"bytes":b64encode(raw).decode("ascii"),"replaces":None})
                if added.get("state")!="added":raise Failed("Exact product intent source not retained.")
                intent_refs.append(added["reference"])
            selected=send("list_product_statement_sources",{"product":saved["product"]})
            if [r["reference"] for r in selected.get("rows",[])[:2]]!=list(reversed(intent_refs)):
                raise Failed("Native intent source selector did not provide retained exact current revisions.")
        statement_before=tuple(path.read_bytes() for path in paths)
        statement_path=workspace/"product-statements-v1.sqlite3"
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            def choose_statement(category,steps,raw,decline=False):
                ui.activate(process,window,keyboard,"Record "+category)
                def combo():
                    document=ui.document(window)
                    nodes=[n for n in ui.nodes(document) if n.getRoleName() in {"combo box","popup button"}
                           and ui.label(n)=="Saved source" and all(ui.has(n,x) for x in
                           (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if document else []
                    return nodes[0] if len(nodes)==1 else None
                ui.tab_to(process,window,keyboard,combo,"Saved source",required=True)
                for _ in range(steps):keyboard.key("Down")
                keyboard.key("Tab")
                reason="Owner checked exact product intent."
                ui.fill(process,window,keyboard,"Reason for recording",reason,
                        authorized_values={"Reason for recording":reason},required=True)
                ui.activate(process,window,keyboard,"Review exact statement")
                expected=raw.decode("ascii").strip()
                def exact_wording():
                    document=ui.document(window)
                    for node in ui.nodes(document) if document else ():
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        if ui.label(node)==expected:return node
                        try:
                            if ui.value(node).strip()==expected:return node
                        except Unsupported:pass
                    return None
                ui.wait(process,exact_wording,"Native product statement review lacked exact selected quote.")
                ui.activate(process,window,keyboard,"Decline review" if decline else "Confirm product statement")
                ui.wait(process,lambda:ui.button(window,"Record "+category if decline else "Read "+category+" source",enabled=True),
                        "Product intent review did not return to current summary.")
            choose_statement("purpose",2,intent_values[0],decline=True)
            if statement_path.exists():raise Failed("Declined statement unexpectedly created approval authority.")
            choose_statement("purpose",2,intent_values[0])
            choose_statement("goal",1,intent_values[1])
            ui.wait(process,lambda:text("Owner-recorded goal · no observed result established"),"Goal was not explicitly unmeasured.")
            ui.activate(process,window,keyboard,"Read goal source")
            ui.wait(process,lambda:text("Goal source",{"heading"}),"Exact goal source was not opened.")
            focus_exact_statement(intent_values[1].decode("ascii").strip(),"approved goal")
            keyboard.key("Escape")
            def goal_return():
                node=ui.button(window,"Read goal source",enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):return node
                return None
            ui.wait(process,goal_return,"Exact goal source did not restore keyboard opener.")
            # All dimensions must coexist visibly in the same selected Product
            # after reviewed purpose/goal, not just in separate profile tests.
            for expected in ("Purpose: retain trusted decisions.","Goal: shorten time to a reviewed decision.",
                             "Owner-recorded goal · no observed result established","General guest commenting","Enterprise guest exception",
                             "Pilot comment results remain unresolved.",
                             "Two reviewed cases · Conflicting reports; policy unchanged."):
                ui.wait(process,lambda:text(expected),"Joined Product summary omitted approved wording or uncertainty: "+expected)
            def exact_reviewed_feature_scopes():
                document=ui.document(window)
                areas=[]
                for node in ui.nodes(document) if document else ():
                    if node.getRoleName() not in {"section","panel","landmark","grouping","region","article","filler"}:continue
                    node.clearCache()
                    if ui.label(node)=="Reviewed features" and ui.has(node,api.STATE_VISIBLE):areas.append(node)
                if len(areas)!=1:return None
                expected=[" ".join(scope.split()) for scope in expected_scopes]
                joined=" ".join(expected)
                def words(node):
                    try:return " ".join(ui.value(node).split())
                    except Unsupported:return ui.label(node)
                matched=[]
                for node in ui.nodes(areas[0]):
                    if node.getRoleName() not in {"paragraph","text","static","label","list item"}:continue
                    node.clearCache()
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    values=[ui.label(node),words(node)]
                    leaves=[words(item) for item in ui.nodes(node) if item!=node and item.getChildCount()==0 and ui.has(item,api.STATE_VISIBLE)]
                    if leaves:values.append(" ".join(" ".join(leaves).split()))
                    # Chromium exposes both visible source scopes as a single
                    # exact paragraph; native hosts may expose distinct leaves.
                    # Either representation must retain both exact owner
                    # strings, in order, in this uniquely named region.
                    if joined in values:return node
                    for value in expected:
                        if value in values and (not matched or matched[-1]!=value):matched.append(value)
                return areas[0] if matched==expected else None
            ui.wait(process,exact_reviewed_feature_scopes,"Joined Reviewed features omitted the exact ordered owner case scopes.")
            ui.activate(process,window,keyboard,"Read purpose source")
            ui.wait(process,lambda:text("Purpose source",{"heading"}),"Joined purpose citation did not open.")
            focus_exact_statement("Purpose: retain trusted decisions.","approved purpose")
            keyboard.key("Escape")
            def focused_button(label):
                node=ui.button(window,label,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):return node
                return None
            ui.wait(process,lambda:focused_button("Read purpose source"),"Joined purpose source lost exact return focus.")
            feature_opener="Open feature: Reviewed guest commenting"
            ui.activate(process,window,keyboard,feature_opener)
            ui.wait(process,lambda:text("Reviewed guest commenting",{"heading"}),"Joined exact feature receipt did not open.")
            for expected in ("Guests may comment","Enterprise approval is required","Comment succeeded","Comment failed",
                             "Reports are observations. They do not change accepted behavior."):
                ui.wait(process,lambda:text(expected),"Joined exact feature omitted accepted or observed distinction.")
            for wording,raw in (("Comment succeeded",feature_raw[2]),("Comment failed",feature_raw[3])):
                opener="Open original source 1 for "+wording
                ui.activate(process,window,keyboard,opener)
                ui.wait(process,lambda:text("Original source",{"heading"}),"Joined exact feature citation did not open.")
                expected=raw.decode("ascii").strip()
                ui.wait(process,lambda:exact_citation("Exact original feature citation",expected),"Joined feature citation did not expose exact original wording.")
                ui.activate(process,window,keyboard,"Back to feature")
                ui.wait(process,lambda:focused_button(opener),"Joined feature source lost exact return focus.")
            ui.activate(process,window,keyboard,"Back to Product summary")
            ui.wait(process,lambda:focused_button(feature_opener),"Joined feature return lost exact summary focus.")
            ui.wait(process,lambda:text("Purpose: retain trusted decisions."),"Joined return lost reviewed purpose.")
            ui.wait(process,lambda:text("Owner-recorded goal · no observed result established"),"Joined return lost unmeasured goal.")
            ui.activate(process,window,keyboard,"Withdraw purpose")
            reason="Purpose needs rewriting."
            ui.fill(process,window,keyboard,"Reason for withdrawal",reason,
                    authorized_values={"Reason for withdrawal":reason},required=True)
            ui.activate(process,window,keyboard,"Review withdrawal")
            ui.activate(process,window,keyboard,"Confirm withdrawal")
            ui.wait(process,lambda:text("Withdrawn. No current statement established."),"Explicit withdrawal not reflected.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Normal Quit after native product intent failed.")
        if tuple(path.read_bytes() for path in paths)!=statement_before:
            raise Failed("Product statement approval changed case, draft, or source database.")
        with owner(workspace,runtime) as send:
            cold=send("read_product_statements",{"product":saved["product"]})
            if (cold.get("purpose",{}).get("state")!="revoked" or cold.get("goal",{}).get("state")!="approved_statement"
                    or cold["goal"].get("measured_outcome")!="not_checked"
                    or cold["goal"]["citation"]["reference"]!=intent_refs[1]
                    or cold["goal"]["citation"]["quote"].encode("utf-8")!=intent_values[1]):
                raise Failed("Native owner statement exact receipt/quote failed cold read.")
            if feature_path.read_bytes()!=feature_bytes or send("read_overview",feature_query)!=feature_summary:
                raise Failed("Joined Product navigation changed exact feature authority.")
            for idx,proof in enumerate(feature_view["report_locators"]):
                source=send("read_evidence",{"reference":proof["reference"],"start_line":proof["start_line"],"end_line":proof["end_line"]})
                if source.get("passage",{}).get("bytes")!=b64encode(feature_raw[idx+2]).decode("ascii"):
                    raise Failed("Joined cold feature citation is not the original report bytes.")
            revised_raw=b"Revised goal.\r\n"
            revised=send("add_evidence",{"caption":"Product Goal.md","bytes":b64encode(revised_raw).decode("ascii"),"replaces":intent_refs[1]})
            if revised.get("state")!="added":raise Failed("Product goal source correction failed.")
            revised_ref=revised["reference"]
            if send("list_product_statement_sources",{"product":saved["product"]}).get("rows",[])[0]["reference"]!=revised_ref:
                raise Failed("Corrected goal is not the exact newest reviewed-source option.")
            stale=send("read_product_statements",{"product":saved["product"]})
            if stale.get("goal")!={"state":"needs_review","receipt":cold["goal"]["receipt"]}:
                raise Failed("Corrected goal retained current approval wording.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            ui.wait(process,lambda:text("Source changed or could not be verified. Current wording is unknown. No observed result established."),
                    "Corrected goal did not become unknown in ordinary native Product.")
            if ui.button(window,"Read goal source",enabled=True):
                raise Failed("Corrected goal exposed obsolete approved source.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Cold corrected product intent quit failed.")
        if paths[0].read_bytes()!=statement_before[0] or paths[2].read_bytes()!=statement_before[2]:
            raise Failed("Product intent correction changed draft or case approval.")
        # Corrected-source review after established owner approval: a declined
        # exact proposal cannot rewrite the old receipt, and only the normal
        # owner Confirm button can append its successor. History is checked
        # cold from the read-only journal (not an ordinary history UI claim).
        import sqlite3,json
        from contextlib import closing
        def goal_records():
            with closing(sqlite3.connect(statement_path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                return db.execute("SELECT sequence,receipt,review_digest,record_digest,body FROM events WHERE product=? AND category='goal' ORDER BY sequence",(saved["product"],)).fetchall()
        original_goal_records=goal_records()
        if len(original_goal_records)!=1 or original_goal_records[0][1]!=cold["goal"]["receipt"]:
            raise Failed("Exact original owner goal receipt missing before supersession.")
        statement_bytes=statement_path.read_bytes()
        preserved_sources=tuple(path.read_bytes() for path in paths)
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            def review_goal_change(decline):
                ui.activate(process,window,keyboard,"Review new goal")
                def combo():
                    document=ui.document(window)
                    nodes=[n for n in ui.nodes(document) if n.getRoleName() in {"combo box","popup button"}
                           and ui.label(n)=="Saved source" and all(ui.has(n,x) for x in
                           (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if document else []
                    return nodes[0] if len(nodes)==1 else None
                ui.tab_to(process,window,keyboard,combo,"Saved source",required=True)
                keyboard.key("Down");keyboard.key("Tab")
                reason="Owner reviewed corrected goal wording."
                ui.fill(process,window,keyboard,"Reason for recording",reason,authorized_values={"Reason for recording":reason},required=True)
                effective=ui.wait(process,lambda:ui.field(window,"Effective from (UTC)"),"Exact correction effective UTC editor unavailable.")
                utc=ui.value(effective)
                try:
                    aware=datetime.fromisoformat(utc.replace("Z","+00:00"))
                    if not utc.endswith("Z") or aware.tzinfo is None or aware.utcoffset()!=timezone.utc.utcoffset(aware):
                        raise ValueError("Missing UTC")
                except ValueError:raise Failed("Correction effective time is not explicit UTC.")
                ui.activate(process,window,keyboard,"Review exact statement")
                phase="decline" if decline else "confirm"
                def review_region():
                    doc=ui.document(window);matches=[]
                    for node in ui.nodes(doc) if doc else ():
                        node.clearCache()
                        if (ui.label(node)=="Review product statement" and node.getRoleName() in
                                {"region","section","panel","landmark","grouping","article"} and ui.has(node,api.STATE_VISIBLE)):
                            matches.append(node)
                    return matches[0] if len(matches)==1 else None
                def scoped_matches(label,roles=None):
                    area=review_region();matches=[]
                    for node in ui.nodes(area) if area else ():
                        node.clearCache()
                        if (ui.label(node)==label and ui.has(node,api.STATE_VISIBLE) and (roles is None or node.getRoleName() in roles)):
                            matches.append(node)
                    return matches
                def exact_content(node,expected):
                    # Respect the actual semantic group/region and visibly
                    # rendered independent text; never substitute the label.
                    normalized=" ".join(expected.split())
                    try:
                        if " ".join(ui.value(node).split())==normalized:return node
                    except Unsupported:pass
                    leaves=[]
                    for leaf in ui.nodes(node):
                        leaf.clearCache()
                        if leaf==node or leaf.getChildCount()!=0 or not ui.has(leaf,api.STATE_VISIBLE):continue
                        try:value=ui.value(leaf).strip()
                        except Unsupported:value=ui.label(leaf).strip()
                        if not value:value=ui.label(leaf).strip()
                        if value:leaves.append(value)
                    return node if " ".join(" ".join(leaves).split())==normalized else None
                def named_value(label,expected,roles):
                    matches=scoped_matches(label,roles)
                    return exact_content(matches[0],expected) if len(matches)==1 else None
                def exact_review_heading():
                    matches=scoped_matches("Review goal",{"heading"})
                    return matches[0] if len(matches)==1 and all(ui.has(matches[0],state) for state in
                        (api.STATE_FOCUSED,api.STATE_SHOWING)) else None
                def boundary(expected):
                    area=review_region()
                    for node in ui.nodes(area) if area else ():
                        node.clearCache()
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        if ui.label(node)==expected:return node
                        try:
                            if ui.value(node).strip()==expected:return node
                        except Unsupported:pass
                    return None
                ui.wait(process,review_region,"Corrected goal review region missing: "+phase)
                ui.wait(process,exact_review_heading,"Corrected goal review heading focus missing: "+phase)
                def proposed_quote():
                    target=named_value("Proposed exact source wording",revised_raw.decode("ascii").strip(),
                        {"region","section","panel","landmark","grouping","article"})
                    if target is not None and all(ui.has(target,state) for state in (api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):
                        return target
                    return None
                ui.wait(process,proposed_quote,"Corrected goal exact visible proposed quote missing: "+phase)
                ui.wait(process,lambda:named_value("Reviewed statement reason",reason,{"grouping","group","panel","section","region"}),
                        "Corrected goal exact visible owner reason missing: "+phase)
                ui.wait(process,lambda:named_value("Reviewed effective UTC",utc.replace("T"," · ").replace("Z"," UTC"),
                        {"grouping","group","panel","section","region"}),"Corrected goal exact visible effective UTC missing: "+phase)
                ui.wait(process,lambda:boundary("Goal · not a measured result"),"Corrected goal measurement boundary missing: "+phase)
                ui.wait(process,lambda:boundary("Does not change case approvals or establish an observed outcome."),
                        "Corrected goal case-approval boundary missing: "+phase)
                quote_node=ui.tab_to(process,window,keyboard,proposed_quote,"Proposed exact source wording",required=True)
                ui.wait(process,lambda:quote_node if proposed_quote()==quote_node and all(ui.has(quote_node,state) for state in
                    (api.STATE_FOCUSED,api.STATE_SHOWING)) else None,"Corrected goal proposed quote focus missing: "+phase)
                print("Native corrected goal review exact visible fields and focus: "+phase,flush=True)
                if statement_path.read_bytes()!=statement_bytes:
                    raise Failed("Preparing corrected goal changed prior authority before owner choice.")
                ui.activate(process,window,keyboard,"Decline review" if decline else "Confirm product statement")
                ui.wait(process,lambda:ui.button(window,"Review new goal" if decline else "Read goal source",enabled=True),"Inline correction did not return to exact expected state.")
                if decline and statement_path.read_bytes()!=statement_bytes:
                    raise Failed("Declining goal correction changed old owner receipt or history.")
                return reason,utc
            review_goal_change(True)
            reason,effective=review_goal_change(False)
            ui.activate(process,window,keyboard,"Read goal source")
            ui.wait(process,lambda:text("Goal source",{"heading"}),"Confirmed corrected goal source did not open.")
            focus_exact_statement(revised_raw.decode("ascii").strip(),"approved superseding goal")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button("Read goal source"),"Confirmed correction source lost keyboard return.")
            ui.wait(process,lambda:text("Owner-recorded goal · no observed result established"),"Confirmed correction claimed a measured outcome.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Cold correction witness did not Quit normally.")
        with owner(workspace,runtime) as send:
            new=send("read_product_statements",{"product":saved["product"]})
            if (new["goal"].get("state")!="approved_statement" or new["goal"]["receipt"]==cold["goal"]["receipt"] or
                    new["goal"]["citation"]["reference"]!=revised_ref or new["goal"]["citation"]["quote"].encode("ascii")!=revised_raw or
                    new["goal"]["reason"]!=reason or new["goal"]["effective_from"]!=effective or new["goal"]["measured_outcome"]!="not_checked" or
                    new["purpose"]!=cold["purpose"]):
                raise Failed("Cold corrected goal receipt did not match actual reviewed choice.")
            for reference,raw in ((intent_refs[1],intent_values[1]),(revised_ref,revised_raw)):
                result=send("read_evidence",{"reference":reference,"start_line":1,"end_line":1})
                if result.get("passage",{}).get("bytes")!=b64encode(raw).decode("ascii"):
                    raise Failed("Original or corrected goal retained source lost exact bytes.")
        history=goal_records()
        if len(history)!=2 or history[0]!=original_goal_records[0] or history[1][1]!=new["goal"]["receipt"]:
            raise Failed("Confirmed correction did not append exactly one new owner event.")
        prior=json.loads(history[0][-1]);event=json.loads(history[1][-1]);decision=event["decision"]
        if (decision["operation"]!="supersede" or decision["previous"]!=prior["receipt"] or decision["reason"]!=reason or
                decision["effective_from"]!=effective or decision["citation"]["reference"]!=revised_ref or
                prior["decision"]["citation"]["reference"]!=intent_refs[1] or
                tuple(path.read_bytes() for path in paths)!=preserved_sources or feature_path.read_bytes()!=feature_bytes):
            raise Failed("Inline correction failed historical receipt linkage or changed case/evidence authority.")
        sealed_history=statement_path.read_bytes()
        with owner(workspace,runtime) as send:
            binding={"product":saved["product"],"category":"goal","receipt":None}
            try:send("read_product_statement_history",binding,authenticated=False)
            except (LocalPeerError,ConnectionError):pass
            else:raise Failed("Untrusted caller could read owner statement history.")
            listing=send("read_product_statement_history",binding)
            rows=listing.get("rows",[])
            if listing.get("state")!="product_statement_history" or len(rows)!=2 or [
                    (r["receipt"],r["previous"],r["operation"]) for r in rows]!=[
                    (new["goal"]["receipt"],cold["goal"]["receipt"],"supersede"),
                    (cold["goal"]["receipt"],None,"approve")]:
                raise Failed("Cold statement history did not preserve exact predecessor and successor receipts.")
            if (rows[0]["effective_from"],rows[0]["recorded_at"],rows[0]["reason"])!=(effective,new["goal"]["recorded_at"],reason):
                raise Failed("Statement history did not preserve distinct effective and recorded decision times.")
            if send("read_product_statement_history",{**binding,"category":"purpose","receipt":rows[1]["receipt"]})!={"state":"unavailable"}:
                raise Failed("Statement history crossed category boundaries.")
            for item,ref,original_bytes,condition in ((rows[0],revised_ref,revised_raw,"original_retained"),
                    (rows[1],intent_refs[1],intent_values[1],"linked_correction")):
                answer=send("read_product_statement_history",{**binding,"receipt":item["receipt"]})
                if (answer.get("state")!="product_statement_history_source" or answer.get("row")!=item or
                        answer.get("source_state")!=condition or answer["citation"].get("reference")!=ref or
                        answer["citation"].get("quote","").encode()!=original_bytes):
                    raise Failed("Historical source did not reopen exact original revision and CRLF bytes.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            ui.activate(process,window,keyboard,"Goal history")
            ui.wait(process,lambda:text("Goal history",{"heading"}),"Ordinary statement history did not open.")
            ui.wait(process,lambda:text(reason),"Owner change reason not rendered in statement history.")
            prior_opener="Read original event 2 source"
            ui.activate(process,window,keyboard,prior_opener)
            ui.wait(process,lambda:text("Original goal wording",{"heading"}),"Historical source heading unavailable.")
            ui.wait(process,lambda:exact_citation("Exact historical statement text",intent_values[1].decode("ascii").strip()),
                    "Exact earlier goal was not visible in the ordinary history reader.")
            ui.wait(process,lambda:text("The original source has a linked correction. This is the original wording, not the correction."),
                    "Ordinary history did not distinguish corrected original evidence from the current revision.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button(prior_opener),"Historical citation did not restore exact keyboard opener.")
            ui.activate(process,window,keyboard,"Read original event 1 source")
            ui.wait(process,lambda:exact_citation("Exact historical statement text",revised_raw.decode("ascii").strip()),
                    "Exact successor goal was not visible in the ordinary history reader.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button("Read original event 1 source"),"Successor citation did not restore exact keyboard opener.")
            ui.activate(process,window,keyboard,"Close goal history")
            ui.wait(process,lambda:focused_button("Goal history"),"Closing history did not restore the Product history opener.")
            ui.wait(process,lambda:text("Owner-recorded goal · no observed result established"),"Reading history changed the current goal state.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Ordinary history did not Quit normally.")
        if statement_path.read_bytes()!=sealed_history or tuple(path.read_bytes() for path in paths)!=preserved_sources or feature_path.read_bytes()!=feature_bytes:
            raise Failed("Reading statement history changed local authority or exact source files.")
        # A populated ordinary fallback uses the same authenticated disposable
        # owner and actual saved case index. Keep this after the four-case
        # understanding/history proof; only the explicit draft save may change
        # the prior journal boundary.
        with owner(workspace,runtime) as send:
            prior=send("read_draft",None)["record"]
            if len(prior["body"]["cases"])!=6:
                raise Failed("Browse pagination requires the exact six joined prior cases.")
            extra=[{"id":uuid4().hex,"name":f"Browse noise {i:02d}" if i<27 else f"Browse other {i:02d}",
                    "condition":"Unknown eligibility","outcome":"Draft only; no approval"} for i in range(44)]
            body={**prior["body"],"cases":prior["body"]["cases"]+extra}
            if send("save_draft",{"revision":prior["revision"],"body":body}).get("state")!="saved":
                raise Failed("Exact 50-case draft save failed.")
            after=send("read_draft",None)["record"]
            if after["body"]!=body or after["revision"]!=prior["revision"]+1:
                raise Failed("Exact 50-case head changed.")
        if (tuple(path.read_bytes() for path in paths[1:])!=preserved_sources[1:] or
                statement_path.read_bytes()!=sealed_history or feature_path.read_bytes()!=feature_bytes):
            raise Failed("Browse setup modified independent authority.")
        browse_files=tuple(sorted(workspace.glob("*.sqlite3")))
        if any(p.is_symlink() or not p.is_file() for p in browse_files):
            raise Failed("Browse requires exact private journal files.")
        browse_bytes={p.name:p.read_bytes() for p in browse_files}
        suffix=" · Saved case"
        wanted=[row["name"]+suffix for row in reversed(extra[:27])]
        all_labels=[row["name"]+suffix for row in sorted(body["cases"],key=lambda r:r["name"].casefold(),reverse=True)]
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            ui.activate(process,window,keyboard,"Browse product items")
            def result_labels():
                document=ui.document(window)
                sections=[] if document is None else [node for node in ui.nodes(document)
                    if ui.label(node)=="Product overview" and node.getRoleName() in
                    {"landmark","region","section","panel","grouping"} and ui.has(node,api.STATE_VISIBLE)
                    and any(ui.label(child)=="Search saved cases" and child.getRoleName() in {"entry","text"}
                            for child in ui.nodes(node))]
                if len(sections)!=1:return None
                return [ui.label(n) for n in ui.nodes(sections[0]) if n.getRoleName()=="push button"
                        and ui.has(n,api.STATE_VISIBLE) and ui.label(n).endswith(suffix)]
            def exact_page(expected):
                actual=result_labels()
                return actual if actual==expected else None
            search_label="Search saved cases"
            search="Browse noise"
            ui.owner_field_edit(process,window,keyboard,search_label,search,
                authorized_values={search_label:search})
            ui.activate(process,window,keyboard,"Apply filters")
            ui.wait(process,lambda:ui.has_status(window,"Page 1 · 24 saved cases · more results available"),
                    "First bounded Browse page unavailable.")
            def sort_control():
                doc=ui.document(window)
                return ui.find(doc,"Sort",{"combo box","popup button"}) if doc else None
            ui.tab_to(process,window,keyboard,sort_control,"Sort",required=True)
            keyboard.key("End");keyboard.key("Tab")
            ui.wait(process,lambda:exact_page(wanted[:24]),"Browse first exact descending page unavailable.")
            ui.activate(process,window,keyboard,"Next page")
            ui.wait(process,lambda:ui.has_status(window,"Page 2 · 3 saved cases"),
                    "Second bounded Browse page unavailable.")
            ui.wait(process,lambda:exact_page(wanted[24:]),"Browse second exact page unavailable.")
            if ui.button(window,"Next page",enabled=True) is not None:
                raise Failed("Final filtered page permitted duplicate continuation.")
            target=wanted[-1]
            ui.activate(process,window,keyboard,target)
            ui.wait(process,lambda:text("Saved draft · not an approval",{"heading"}),
                    "Saved-draft heading was missing in the ordinary Browse detail.")
            ui.wait(process,lambda:ui.has_status(window,"No current approved baseline was established for this case."),
                    "Unreviewed case lacked its exact unknown approval boundary.")
            if text("Approved baseline",{"heading"}) is not None:
                raise Failed("Unreviewed case represented as approved.")
            ui.activate(process,window,keyboard,"Back to results")
            ui.wait(process,lambda:exact_page(wanted[24:]),"Returned page identity changed.")
            def focused_target():
                node=ui.button(window,target,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
                return None
            ui.wait(process,focused_target,"Browse page-two keyboard return did not regain exact row.")
            field=ui.owner_named_field(window,search_label)
            if field is None or ui.value(field)!=search:
                raise Failed("Page-two return changed the applied search.")
            ui.activate(process,window,keyboard,"Reset filters")
            ui.wait(process,lambda:exact_page(all_labels[:24]),"Reset discarded explicit descending sort or row membership.")
            field=ui.owner_named_field(window,search_label)
            if field is None or ui.value(field)!="":
                raise Failed("Reset filters retained old search text.")
            ui.activate(process,window,keyboard,"Return to workspace")
            def focused_launcher():
                node=focused_button("Browse product items")
                return node if node is not None and ui.has(node,api.STATE_SHOWING) else None
            ui.wait(process,focused_launcher,"Paged Browse return did not focus its exact launcher.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Browse pagination did not Quit normally.")
        with owner(workspace,runtime) as send:
            if send("read_draft",None)["record"]!=after:raise Failed("Cold Browse changed saved draft.")
        if {p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}!=browse_bytes:
            raise Failed("Browse read changed private journals.")
        print("PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_PAGINATION_PASS",flush=True)
        # A second installed pass explicitly changes one draft name through the
        # running owner while the UI still holds its old page cursor. This is
        # a single fixed disposable-owner action; not a generic IPC gateway,
        # product feature, or an agent authorization.
        changed_body={**after["body"],"cases":[dict(case) for case in after["body"]["cases"]]}
        changed=next(case for case in changed_body["cases"] if case["id"]==extra[26]["id"])
        if changed["name"]!="Browse noise 26":
            raise Failed("Stale pagination mutation did not identify its exact disposable case.")
        changed["name"]="Browse noise 00 revised"
        def change_disposable_browse_head(proc,step="browse"):
            # Three fixed, explicitly enumerated edits in the same disposable
            # workspace; callers cannot supply arbitrary paths or payloads.
            if step=="browse":base_record=after;new_body=changed_body
            elif step=="search-first":
                base_record={**after,"revision":after["revision"]+1,"receipt":current_receipt};new_body=search_first_body
            elif step=="search-second":
                base_record={**after,"revision":after["revision"]+2,"receipt":search_receipt};new_body=search_second_body
            else:raise Failed("Unexpected disposable owner edit.")
            import json
            import socket
            from engine.python.workspace_ipc import MAX_DESKTOP_FRAME, _pair_map, _read_frame, _require_peer, _send_frame
            # All directories are this function's own fresh TemporaryDirectory,
            # not an environment-selected product or any external recipient.
            if (root.parent!=cwd.resolve().parent or not root.name.startswith("pbu-") or
                    workspace!=root/"data"/"org.productbrain.desktop"/"workspace-v1" or
                    runtime!=root/"run"/"productbrain" or proc.poll() is not None):
                raise Failed("Independent Browse owner path or process changed.")
            def identity(info):
                return (info.st_dev,info.st_ino,info.st_mode,info.st_uid,info.st_nlink,info.st_size)
            def private_directory(path):
                info=path.lstat()
                if (path.resolve(strict=True)!=path or not stat.S_ISDIR(info.st_mode) or
                        info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700):
                    raise Failed("Independent Browse owner directory is not private.")
                return info
            workspace_info=private_directory(workspace)
            runtime_info=private_directory(runtime)
            record=workspace/".productbrain.owner.json"
            try:
                info=record.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or
                        stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or not 1<=info.st_size<=512):
                    raise Failed("Independent Browse owner record is not private.")
                with os.fdopen(os.open(record,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC),"rb") as file:
                    if identity(os.fstat(file.fileno()))!=identity(info):
                        raise Failed("Independent Browse owner record changed.")
                    payload=file.read(513)
                    if (len(payload)!=info.st_size or identity(os.fstat(file.fileno()))!=identity(info) or
                            identity(record.lstat())!=identity(info)):
                        raise Failed("Independent Browse owner record changed during read.")
                peer=json.loads(payload.decode("utf-8"),object_pairs_hook=_pair_map)
                if (not isinstance(peer,dict) or set(peer)!={"workspace","incarnation","pid","desktop_key"} or
                        peer["workspace"]!=f"{workspace_info.st_dev:x}:{workspace_info.st_ino:x}" or
                        type(peer["pid"]) is not int or peer["pid"]<=1 or
                        any(not isinstance(peer[k],str) or not re.fullmatch(r"[0-9a-f]{32}",peer[k])
                            for k in ("incarnation","desktop_key"))):
                    raise Failed("Independent Browse owner did not bind this exact workspace.")
                pid=peer["pid"]
                def proc_stat(number):
                    raw=(Path("/proc")/str(number)/"stat").read_text()
                    fields=raw[raw.rfind(")")+2:].split()
                    return int(fields[1]),fields[19]
                start=proc_stat(pid)[1]
                ancestor=pid
                for _ in range(4):
                    if ancestor==proc.pid:break
                    if ancestor<=1:raise Failed("Independent Browse owner is not the launched app's descendant.")
                    ancestor=proc_stat(ancestor)[0]
                else:raise Failed("Independent Browse owner ancestry unavailable.")
                if (Path("/proc")/str(pid)).stat().st_uid!=os.geteuid():
                    raise Failed("Independent Browse owner UID differs.")
                endpoint=runtime/(peer["incarnation"]+".sock")
                socket_info=endpoint.lstat()
                if (not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid!=os.geteuid() or
                        stat.S_IMODE(socket_info.st_mode)!=0o600 or len(os.fsencode(endpoint))>107):
                    raise Failed("Independent Browse owner endpoint is not exact and private.")
                nonce=uuid4().hex
                binding={"version":1,"workspace":peer["workspace"],"incarnation":peer["incarnation"],"nonce":nonce}
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                    conn.settimeout(5)
                    conn.connect(str(endpoint))
                    _require_peer(conn,pid=pid)
                    if (proc.poll() is not None or proc_stat(pid)[1]!=start or
                            identity(record.lstat())!=identity(info) or identity(endpoint.lstat())!=identity(socket_info) or
                            identity(private_directory(workspace))[:2]!=identity(workspace_info)[:2] or
                            identity(private_directory(runtime))[:2]!=identity(runtime_info)[:2]):
                        raise Failed("Independent Browse owner changed before the single save.")
                    _send_frame(conn,{**binding,"operation":"save_draft","key":peer["desktop_key"],
                        "value":{"revision":base_record["revision"],"body":new_body}},MAX_DESKTOP_FRAME)
                    reply=_read_frame(conn,MAX_DESKTOP_FRAME)
                if (type(reply) is not dict or set(reply)!=(set(binding)|{"operation","value"}) or
                        type(reply["version"]) is not int or any(reply[k]!=v for k,v in binding.items()) or
                        reply["operation"]!="save_draft_result" or
                        proc.poll() is not None or proc_stat(pid)[1]!=start):
                    raise Failed("Independent Browse owner save reply did not bind the same operation.")
                result=reply["value"]
                if (type(result) is not dict or set(result)!={"state","product","draft","revision","receipt"} or
                        result["state"]!="saved" or type(result["revision"]) is not int or
                        result["revision"]!=base_record["revision"]+1 or result["product"]!=base_record["product"] or
                        result["draft"]!=base_record["draft"] or
                        not re.fullmatch(r"[0-9a-f]{32}",result.get("receipt","")) or result["receipt"]==base_record["receipt"]):
                    raise Failed("Independent Browse owner did not confirm its exact next draft revision.")
                return result["receipt"]
            except (OSError,ValueError,KeyError,TypeError,IndexError):
                # Never put the rendezvous token, frame, identifiers or raw
                # error content in a hosted log.
                raise Failed("Independent Browse fixed owner save could not be qualified.") from None
        changed_wanted=[case["name"]+suffix for case in sorted(
            (case for case in changed_body["cases"] if case["name"].startswith("Browse noise")),
            key=lambda case:case["name"].casefold(),reverse=True)]
        changed_all=[case["name"]+suffix for case in sorted(changed_body["cases"],
            key=lambda case:case["name"].casefold(),reverse=True)]
        if len(changed_wanted)!=27 or changed_wanted==wanted:
            raise Failed("Independent Browse stale fixture does not change exact pagination order.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            ui.activate(process,window,keyboard,"Browse product items")
            ui.owner_field_edit(process,window,keyboard,search_label,search,authorized_values={search_label:search})
            ui.activate(process,window,keyboard,"Apply filters")
            ui.wait(process,lambda:ui.has_status(window,"Page 1 · 24 saved cases · more results available"),
                    "Stale Browse first old page unavailable.")
            ui.tab_to(process,window,keyboard,sort_control,"Sort",required=True)
            keyboard.key("End");keyboard.key("Tab")
            ui.wait(process,lambda:exact_page(wanted[:24]),"Stale Browse first old page order differed.")
            ui.activate(process,window,keyboard,"Next page")
            ui.wait(process,lambda:exact_page(wanted[24:]),"Stale Browse second old page order differed.")
            # The old page is actually on-screen at the time of this owner
            # transaction. No app restart, simulated response, or direct DB edit.
            current_receipt=change_disposable_browse_head(process)
            after_edit_bytes={p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}
            if (set(after_edit_bytes)!=set(browse_bytes) or
                    any(after_edit_bytes[name]!=original for name,original in browse_bytes.items()
                        if name!="drafts-v1.sqlite3") or
                    after_edit_bytes["drafts-v1.sqlite3"]==browse_bytes["drafts-v1.sqlite3"]):
                raise Failed("The deliberate draft edit changed independent authority or did not persist.")
            ui.activate(process,window,keyboard,"Previous page")
            refreshed_message="Saved results changed. Showing the first page of the current search."
            # This is a non-destructive refresh status, not an error alert.
            # Observe the exact message and the independently calculated
            # replacement page, never infer successful refresh from a click.
            try:
                ui.wait(process,lambda:ui.has_status(window,refreshed_message),
                        "Installed Browse did not announce the exact refreshed saved results.")
            except Failed:
                document=ui.document(window)
                roles={}
                if document is not None:
                    for node in ui.nodes(document):
                        node.clearCache()
                        if not ui.has(node,api.STATE_VISIBLE):continue
                        if ui.label(node)==refreshed_message:roles[node.getRoleName()]=roles.get(node.getRoleName(),0)+1
                print("Browse refresh diagnostic: "+f"message_roles={roles} fresh_page={exact_page(changed_wanted[:24]) is not None} "
                      +f"old_page={exact_page(wanted[:24]) is not None} pending={bool(ui.has_status(window,'Checking current saved cases…'))} "
                      +f"error={bool(ui.has_alert(window,'Could not recheck the saved results. Try again.'))}",flush=True)
                raise
            ui.wait(process,lambda:exact_page(changed_wanted[:24]),"Installed Browse did not refresh exact first page.")
            def focused_results():
                document=ui.document(window)
                hits=[]
                if document is not None:
                    for node in ui.nodes(document):
                        node.clearCache()
                        if ui.label(node)=="Product search results" and all(ui.has(node,state) for state in
                                (api.STATE_VISIBLE,api.STATE_FOCUSED,api.STATE_SHOWING)):
                            hits.append(node)
                return hits[0] if len(hits)==1 else None
            ui.wait(process,focused_results,"Stale Browse did not restore keyboard focus to refreshed results.")
            field=ui.owner_named_field(window,search_label)
            if field is None or ui.value(field)!=search:
                raise Failed("Stale Browse refresh discarded the applied search.")
            ui.activate(process,window,keyboard,"Next page")
            ui.wait(process,lambda:exact_page(changed_wanted[24:]),"Refreshed next page duplicated or omitted exact rows.")
            ui.activate(process,window,keyboard,"Reset filters")
            ui.wait(process,lambda:exact_page(changed_all[:24]),"Reset after stale refresh discarded explicit sort.")
            field=ui.owner_named_field(window,search_label)
            if field is None or ui.value(field)!="":
                raise Failed("Reset after stale refresh did not clear the search.")
            ui.activate(process,window,keyboard,"Return to workspace")
            ui.wait(process,focused_launcher,"Stale Browse return lost exact launcher.")
            ui.wait(process,lambda:text("Owner-recorded goal · no observed result established"),
                    "Draft-only Browse refresh changed the existing, unmeasured goal presentation.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Stale Browse pagination did not Quit normally.")
        with owner(workspace,runtime) as send:
            cold_browse=send("read_draft",None)["record"]
            if (cold_browse["body"]!=changed_body or cold_browse["receipt"]!=current_receipt or
                    cold_browse["revision"]!=after["revision"]+1 or cold_browse["product"]!=after["product"] or
                    cold_browse["draft"]!=after["draft"]):
                raise Failed("Cold Browse did not preserve the exact deliberate owner revision.")
        final_browse_bytes={p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}
        if final_browse_bytes!=after_edit_bytes:
            raise Failed("Stale Browse browsing or restart changed a post-save private journal.")
        print("PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_STALE_PASS",flush=True)
        # Search uses a live exact owner receipt, not the stale initial shell
        # revision. No ambiguous match may auto-open a product case.
        search_first_body={**changed_body,"cases":[dict(row) for row in changed_body["cases"]]}
        first=next(row for row in search_first_body["cases"] if row["id"]==extra[23]["id"])
        if first["name"]!="Browse noise 23":raise Failed("Unexpected search mutation source.")
        first["name"]="Browse noise 23 revised"
        search_second_body={**search_first_body,"cases":[dict(row) for row in search_first_body["cases"]]}
        second=next(row for row in search_second_body["cases"] if row["id"]==extra[22]["id"])
        if second["name"]!="Browse noise 22":raise Failed("Unexpected second search mutation source.")
        second["name"]="Browse noise 22 revised"
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            query_label="Search by name or ID"
            def open_search(query,previous=""):
                ui.tab_to(process,window,keyboard,lambda:ui.search_launcher(window),"Search",required=True)
                keyboard.key("Return")
                ui.wait(process,lambda:text("Find in ProductBrain",{"dialog"}),"Ordinary command search not open.")
                if ui.button(window,"Use standard search form",enabled=True) is not None:
                    ui.activate(process,window,keyboard,"Use standard search form")
                if query:
                    ui.owner_field_edit(process,window,keyboard,query_label,query,expected=previous,authorized_values={query_label:query})
                else:
                    field=ui.tab_to(process,window,keyboard,lambda:ui.owner_named_field(window,query_label),query_label,required=True)
                    if ui.value(field)!=previous:raise Failed("Recent search query identity changed.")
                    keyboard.key("ctrl+a");keyboard.key("BackSpace")
                    ui.wait(process,lambda:field if ui.value(field)=="" else None,"Recent query did not clear.")
                keyboard.key("Return")
            def focused_hit(label):
                node=ui.button(window,label,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
                return None
            open_search("Browse noise")
            hit="Browse noise 21 · Saved draft case"
            ui.wait(process,lambda:ui.button(window,hit,enabled=True),"Exact ordinary scoped result missing.")
            ui.wait(process,lambda:ui.button(window,"Browse noise 23 · Saved draft case",enabled=True),"Ambiguous second ordinary result missing.")
            if text("Browse noise 21",{"heading"}) is not None or ui.button(window,"Open saved case") is not None:
                raise Failed("An ambiguous query auto-opened a case.")
            ui.activate(process,window,keyboard,hit)
            ui.wait(process,lambda:text("Browse noise 21",{"heading"}),"Selected result heading unavailable.")
            ui.activate(process,window,keyboard,"Back to results")
            ui.wait(process,lambda:focused_hit(hit),"Back did not restore exact search result focus.")
            field=ui.owner_named_field(window,query_label)
            if field is None or ui.value(field)!="Browse noise":raise Failed("Back changed exact search term.")
            ui.activate(process,window,keyboard,hit)
            ui.activate(process,window,keyboard,"Open saved case")
            ui.wait(process,lambda:text("Browse noise 21",{"heading"}),"Exact saved-case destination missing.")
            ui.wait(process,lambda:text("Saved draft · not an approval",{"heading"}),"Search route lost draft boundary.")
            ui.wait(process,lambda:ui.has_status(window,"No current approved baseline was established for this case."),"Search route implied approval.")
            ui.activate(process,window,keyboard,"Return to previous view")
            ui.wait(process,lambda:ui.search_launcher(window),"Direct case return lost search access.")
            if {p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}!=final_browse_bytes:
                raise Failed("Ordinary search route modified a private journal.")
            open_search("Browse noise 23",previous="Browse noise")
            old_hit="Browse noise 23 · Saved draft case"
            ui.wait(process,lambda:ui.button(window,old_hit,enabled=True),"Old exact search candidate unavailable.")
            search_receipt=change_disposable_browse_head(process,"search-first")
            ui.activate(process,window,keyboard,old_hit)
            ui.wait(process,lambda:ui.has_status(window,"Saved results changed. Select a freshly checked result."),"Search accepted an old displayed result after owner save.")
            if ui.button(window,"Open saved case") is not None:raise Failed("Stale search candidate opened a detail.")
            new_hit="Browse noise 23 revised · Saved draft case"
            ui.wait(process,lambda:ui.button(window,new_hit,enabled=True),"Fresh renamed candidate unavailable.")
            ui.activate(process,window,keyboard,new_hit)
            ui.wait(process,lambda:text("Browse noise 23 revised",{"heading"}),"Fresh renamed detail unavailable.")
            final_search_receipt=change_disposable_browse_head(process,"search-second")
            ui.activate(process,window,keyboard,"Open saved case")
            refusal="The saved case changed or is unavailable. Return to Search and select it again."
            try:
                ui.wait(process,lambda:ui.scoped_alert(window,"Saved product case",refusal),
                        "Stale search route did not withhold its record.")
            except Failed:
                print("Stale search route diagnostic: "+f"requested_heading={text('Saved product case',{'heading'}) is not None} "
                      f"return_control={ui.button(window,'Return to previous view') is not None} "
                      f"exact_alert={ui.has_alert(window,refusal) is not None} "
                      f"draft_detail={text('Saved draft · not an approval',{'heading'}) is not None}",flush=True)
                raise
            if text("Saved draft · not an approval",{"heading"}) is not None:
                raise Failed("Search navigation used a stale saved receipt.")
            ui.activate(process,window,keyboard,"Return to previous view")
            open_search("",previous="Browse noise 23")
            ui.wait(process,lambda:ui.button(window,new_hit,enabled=True),"Fresh recent item was not rechecked.")
            if ui.button(window,old_hit) is not None:raise Failed("Old cached search name remained in recent items.")
            keyboard.key("Escape")
            query="What changed in guest policy?"
            open_search(query)
            if ui.has_status(window,"Prepared locally. Nothing sent."):
                raise Failed("Typing a query automatically prepared a request.")
            ui.activate(process,window,keyboard,"Prepare a request")
            ui.wait(process,lambda:ui.has_status(window,"Prepared locally. Nothing sent."),"Explicit free-text request was not prepared locally.")
            ui.wait(process,lambda:text(query),"Exact prepared local request text unavailable.")
            ui.activate(process,window,keyboard,"Clear prepared request")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Scoped search witness did not Quit.")
        with owner(workspace,runtime) as send:
            latest=send("read_draft",None)["record"]
            if latest["body"]!=search_second_body or latest["receipt"]!=final_search_receipt or latest["revision"]!=after["revision"]+3:
                raise Failed("Cold search did not retain the exact deliberate owner edits.")
        after_search={p.name:p.read_bytes() for p in sorted(workspace.glob("*.sqlite3"))}
        if set(after_search)!=set(final_browse_bytes) or any(after_search[name]!=raw for name,raw in final_browse_bytes.items() if name!="drafts-v1.sqlite3"):
            raise Failed("Search actions modified independent approval/evidence authority.")
        print("PRODUCTBRAIN_ORDINARY_SCOPED_SEARCH_ACTIONS_PASS",flush=True)
        print("PRODUCTBRAIN_ORDINARY_PRODUCT_STATEMENT_HISTORY_PASS",flush=True)
        print("PRODUCTBRAIN_ORDINARY_PRODUCT_UNDERSTANDING_JOINED_PASS",flush=True)
        print("PRODUCTBRAIN_ORDINARY_PRODUCT_STATEMENT_SUPERSESSION_PASS",flush=True)
        print("PRODUCTBRAIN_ORDINARY_PRODUCT_STATEMENTS_PASS",flush=True)
    if parent_snapshot()!=parent_before:
        raise Failed("Independent overview qualification changed the earlier integrated witness journal inventory.")
    print("PRODUCTBRAIN_ORDINARY_PRODUCT_CASE_UNDERSTANDING_PASS",flush=True)


def qualify_claim_conflict(api,bus_error,binary,cwd,engine,*,no_reports=False):
    """Independent exact owner-approved reports, no mutation of parent profile."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from test_approval_owner_ipc import owner
    parent=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))):
        raise Failed("Claim comparison requires exact hosted owner profile.")
    def snapshot(path):
        paths=tuple(sorted(path.glob("*.sqlite3")))
        if not {"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}<={p.name for p in paths} or any(p.is_symlink() for p in paths):
            raise Failed("Claim comparison requires exact private journals.")
        return {p.name:p.read_bytes() for p in paths}
    parent_before=snapshot(parent_workspace)
    with TemporaryDirectory(prefix="pbc-",dir=cwd.resolve().parent) as tmp:
        root=Path(tmp).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Claim comparison runtime path too long.")
        env={**os.environ,**xdg}
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Claim comparison profile not fresh.")
            cases=[{"id":initial["body"]["active_case"],"name":"Guest commenting","condition":"Guest","outcome":"Guests may comment"},
                   {"id":uuid4().hex,"name":"Enterprise guest exception","condition":"Enterprise guest","outcome":"Enterprise approval is required"}]
            saved=send("save_draft",{"revision":0,"body":{"title":"Review conflicting pilot reports","active_case":cases[0]["id"],"cases":cases}})
            if saved.get("state")!="saved":raise Failed("Claim comparison case save failed.")
            raw=(b"Guests may comment.\r\n",b"Enterprise approval is required.\n",b"Guest comment persisted in pilot.\r\n",b"Guest comment did not persist in pilot.\n")
            refs=[]
            for caption,content in zip(("Guest policy.md","Enterprise policy.md","Pilot report A.md","Pilot report B.md"),raw,strict=True):
                report=send("add_evidence",{"caption":caption,"bytes":b64encode(content).decode("ascii"),"replaces":None})
                if report.get("state")!="added":raise Failed("Claim comparison original source not retained.")
                refs.append(report["reference"])
            endpoints=[]
            for i,case in enumerate(cases):
                req={"product":saved["product"],"case_id":case["id"],"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                     "locators":[{"reference":refs[i],"start_line":None,"end_line":None}],"metadata":{
                     "conditions":[{"role":"guest"} if i==0 else {"role":"guest","plan":"enterprise"}],"outcome":case["outcome"],
                     "protections":{"state":"recorded","items":["Paid editor stays"]} if i==0 else {"state":"none","items":[]},
                     "exclusions":{"state":"none","items":[]},"questions":{"state":"recorded","items":["Pilot observations disagree."]},
                     "effective_from":"2020-01-01T00:00:00Z","effective_end":{"state":"open"}}}
                review=send("prepare_baseline",req)
                if review.get("state")!="review_required":raise Failed("Claim comparison exact baseline review failed.")
                receipt=send("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":review["review_digest"]})
                if receipt.get("state")!="recorded":raise Failed("Claim comparison baseline not approved.")
                endpoints.append({"case_id":case["id"],"baseline_receipt":receipt["receipt"]})
            membership={"product":saved["product"],"title":"Pilot guest reports","general":endpoints[0],"exception":endpoints[1],
                        "reports":[{"citation":{"reference":refs[i],"start_line":1,"end_line":1},"statement":label,"cohort":["pilot-guests"],
                        "start":"2020-01-01T00:00:00Z","end":"2020-01-02T00:00:00Z","predicate":"comment-persisted","unit":"boolean","polarity":i==2}
                        for i,label in ((2,"Comment succeeded"),(3,"Comment failed"))]}
            if no_reports:membership["reports"]=[]
            prepared=send("prepare_feature",membership)
            if prepared.get("state")!="review_required":raise Failed("Claim comparison feature review failed.")
            approved=send("approve_feature",{**membership,"choice":"approve_feature_membership","attempt":uuid4().hex,"review_digest":prepared["review_digest"]})
            if approved.get("state")!="recorded":raise Failed("Claim comparison feature record failed.")
            scope={"product":saved["product"],"feature":approved["feature"],"receipt":approved["receipt"]}
            if no_reports:
                view=send("read_current_feature",scope)
                if (view.get("conflict")!={"state":"no_reports","policy_changed":False} or view.get("report_locators")!=[] or
                    view.get("report_contexts")!=[] or send("read_current_feature",{**scope,"product":"f"*32})!={"state":"unavailable"} or
                    send("read_current_feature",{**scope,"receipt":"f"*32})!={"state":"unknown"}):
                    raise Failed("No-report exact feature scope was not fail-closed.")
            else:
                if send("read_current_feature",scope).get("conflict",{}).get("source_independence")!="unknown":
                    raise Failed("Distinct files were treated as independent origins without classification.")
                choices=send("list_evidence_lineage",{"product":saved["product"]})
                binding={**choices["binding"],"case_id":cases[0]["id"]}
                for ref in refs[2:]:
                    item=next(row for row in choices["sources"] if row["reference"]==ref)
                    selected={k:item[k] for k in ("reference","source_id","content_sha")}
                    result=send("record_evidence_lineage",{"binding":binding,"source":selected,"relation":"independent","parent":None})
                    if result.get("state")!="lineage":raise Failed("Exact owner classified report origin unavailable.")
                view=send("read_current_feature",scope)
                if (view.get("conflict",{}).get("source_independence")!="distinct_recorded_origins" or
                        view["conflict"].get("comparison")!={"predicate":"same","audience":"overlaps","time":"overlaps","unit":"same"} or
                        view["conflict"].get("policy_changed") is not False or
                        send("read_current_feature",{**scope,"product":"f"*32})!={"state":"unavailable"}):
                    raise Failed("Claim comparison scope/origin/dimension guard failed.")
        before=snapshot(workspace)
        ui=Desktop(api,bus_error)
        if no_reports:
            for _ in range(2):
                with launched(binary,root,env=env) as process:
                    window,keyboard=enter(ui,process)
                    def read_text(value):
                        root_node=ui.document(window)
                        for node in ui.nodes(root_node) if root_node else ():
                            if not ui.has(node,api.STATE_VISIBLE):continue
                            if ui.label(node)==value:return node
                            try:
                                if ui.value(node).strip()==value:return node
                            except Unsupported:pass
                        return None
                    ui.activate(process,window,keyboard,"Product")
                    ui.wait(process,lambda:read_text("Two reviewed cases · No observational evidence linked."),"No-report feature summary unavailable.")
                    opener="Open feature: Pilot guest reports"
                    ui.activate(process,window,keyboard,opener)
                    for value in ("Guests may comment","Enterprise approval is required","Paid editor stays",
                        "No observational evidence is linked to this feature."):
                        ui.wait(process,lambda value=value:read_text(value),"No-report feature omitted "+value)
                    if any(read_text(value) is not None for value in ("Comment succeeded","Comment failed")) or ui.button(window,"Inspect competing reports",enabled=True) is not None:
                        raise Failed("No-report feature substituted unrelated observations.")
                    ui.activate(process,window,keyboard,"Back to Product summary")
                    def returned():
                        node=ui.button(window,opener,enabled=True)
                        if node is not None:
                            node.clearCache()
                            if ui.has(node,api.STATE_FOCUSED):return node
                        return None
                    ui.wait(process,returned,"No-report feature keyboard return lost exact opener.")
                    ui.activate(process,window,keyboard,"Quit")
                    if process.wait(timeout=9)!=0:raise Failed("No-report feature Quit failed.")
            with owner(workspace,runtime) as send:
                cold=send("read_current_feature",scope)
                if (cold.get("conflict")!=view.get("conflict") or cold.get("view",{}).get("rows")!=view.get("view",{}).get("rows")
                        or cold.get("report_locators")!=[]):
                    raise Failed("Cold no-report feature changed protected or scoped behavior.")
            if snapshot(workspace)!=before or snapshot(parent_workspace)!=parent_before:
                raise Failed("No-report feature read changed private authority.")
            print("PRODUCTBRAIN_ORDINARY_FEATURE_NO_REPORTS_PASS",flush=True)
            return
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            def text(value):
                document=ui.document(window)
                for node in ui.nodes(document) if document else ():
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    if ui.label(node)==value:return node
                    try:
                        if ui.value(node).strip()==value:return node
                    except Unsupported:pass
                return None
            def focused(label):
                node=ui.button(window,label,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED):return node
                return None
            def comparison_toggle(label):
                allowed={"Show original passages without comparison","Compare reports"}
                if label not in allowed:raise Failed("Unexpected claim comparison toggle.")
                document=ui.document(window)
                hits=[]
                for node in ui.nodes(document) if document else ():
                    if node.getRoleName() not in {"push button","toggle button"}:continue
                    node.clearCache()
                    if ui.label(node)==label and all(ui.has(node,state) for state in
                            (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):hits.append(node)
                return hits[0] if len(hits)==1 else None
            def toggle_focused(label):
                target=comparison_toggle(label)
                if target is not None:
                    target.clearCache()
                    if ui.has(target,api.STATE_FOCUSED) and ui.has(target,api.STATE_SHOWING):return target
                return None
            def inspect_toggle(label,next_label):
                target=ui.tab_to(process,window,keyboard,lambda:comparison_toggle(label),label,required=True)
                ui.wait(process,lambda:target if toggle_focused(label)==target else None,
                    "Exact claim comparison toggle did not receive showing keyboard focus.")
                keyboard.key("Return")
                ui.wait(process,lambda:toggle_focused(next_label),
                    "Claim comparison toggle did not retain the exact new accessible control and focus.")
            def pair():
                for content in raw[2:]:
                    if text(content.decode("ascii").strip()) is None:return None
                return True
            ui.activate(process,window,keyboard,"Product")
            ui.activate(process,window,keyboard,"Open product features")
            ui.activate(process,window,keyboard,"Pilot guest reports")
            ui.activate(process,window,keyboard,"Inspect competing reports")
            ui.wait(process,pair,"Both exact report passages did not appear.")
            for wording in ("Opposite claims about the same audience","These are distinct recorded origins. That does not settle which claim applies."):
                ui.wait(process,lambda:text(wording),"Exact comparison wording unavailable.")
            def comparison_article():
                document=ui.document(window)
                matches=[]
                for node in ui.nodes(document) if document else ():
                    node.clearCache()
                    if (node.getRoleName() in {"article","landmark","section","panel","region","grouping"}
                            and ui.label(node)=="Competing evidence" and ui.has(node,api.STATE_VISIBLE)):
                        matches.append(node)
                return matches[0] if len(matches)==1 else None
            def disclosure(*,focus=False):
                article=comparison_article();matches=[]
                for node in ui.nodes(article) if article else ():
                    node.clearCache()
                    if (ui.label(node)=="Recorded comparison scope" and node.getRoleName() in {"push button","toggle button"}
                            and all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))):
                        matches.append(node)
                if len(matches)!=1:return None
                node=matches[0]
                if focus and not all(ui.has(node,state) for state in (api.STATE_FOCUSED,api.STATE_SHOWING)):return None
                return node
            def scope_regions():
                article=comparison_article();matches=[]
                for node in ui.nodes(article) if article else ():
                    node.clearCache()
                    if (ui.label(node)=="Exact recorded comparison scope" and node.getRoleName() in
                            {"landmark","panel","section","region","grouping","article"} and ui.has(node,api.STATE_VISIBLE)):
                        matches.append(node)
                return matches
            qualifiers=(("Observed predicate","comment-persisted"),("Customer cohort","pilot-guests"),
                        ("Window (UTC)","2020-01-01T00:00:00Z – 2020-01-02T00:00:00Z"),("Measurement unit","boolean"))
            # The owner-created record, not the DOM, establishes the expected scope.
            for report in view.get("report_contexts",[]):
                if (report.get("predicate")!=qualifiers[0][1] or report.get("cohort")!=[qualifiers[1][1]]
                        or report.get("start")!="2020-01-01T00:00:00Z" or report.get("end")!="2020-01-02T00:00:00Z"
                        or report.get("unit")!=qualifiers[3][1]):
                    raise Failed("Owner-recorded comparison scope differs from the qualified scenario.")
            if len(view.get("report_contexts",[]))!=2:
                raise Failed("Owner-recorded comparison scope requires two reports.")
            scope_diagnostic="scope region absent"
            def exact_qualifiers():
                nonlocal scope_diagnostic
                matches=scope_regions()
                if len(matches)!=1:
                    scope_diagnostic=f"visible scope regions: {len(matches)}"
                    return None
                region=matches[0]
                labels=tuple(label for label,_ in qualifiers)
                rows=[]
                for node in ui.nodes(region):
                    node.clearCache()
                    if (node.getRoleName() in {"grouping","panel","section","region","landmark","article"}
                            and ui.label(node) in labels and ui.has(node,api.STATE_VISIBLE)):
                        rows.append(node)
                if tuple(ui.label(row) for row in rows)!=labels:
                    scope_diagnostic=f"named rows: {len(rows)}; exact row order: false"
                    return None
                for index,(row,(label,value)) in enumerate(zip(rows,qualifiers,strict=True)):
                    # WebKit can expose a row's exact rendered text directly
                    # or expose its definition as a separate visible object.
                    # The group's accessible name is only the static label;
                    # independently read its content, never its name as value.
                    try:row_text=" ".join(ui.value(row).split())
                    except Unsupported:row_text=""
                    if row_text in {value,label+" "+value}:continue
                    # Each exact value must be inside its own unique named row;
                    # no whole-region concatenation or substring.
                    found=False
                    for node in ui.nodes(row):
                        node.clearCache()
                        if node==row or not ui.has(node,api.STATE_VISIBLE):continue
                        if ui.label(node)==value:
                            found=True;break
                        try:
                            if " ".join(ui.value(node).split())==value:
                                found=True;break
                        except Unsupported:pass
                    if not found:
                        scope_diagnostic=f"exact visible value absent in row {index+1}"
                        return None
                scope_diagnostic="complete"
                return region
            def wait_exact_qualifiers(message):
                try:return ui.wait(process,exact_qualifiers,message)
                except Failed as error:
                    raise Failed(f"{error} ({scope_diagnostic})") from error
            if scope_regions():raise Failed("Recorded comparison scope exposed qualifiers before disclosure.")
            control=ui.tab_to(process,window,keyboard,disclosure,"Recorded comparison scope",required=True)
            ui.wait(process,lambda:control if disclosure(focus=True)==control else None,"Comparison scope opener did not receive exact keyboard focus.")
            keyboard.key("Return")
            wait_exact_qualifiers("Recorded comparison scope omitted exact ordered visible qualifiers.")
            ui.wait(process,lambda:control if disclosure(focus=True)==control else None,"Opening comparison scope lost exact keyboard focus.")
            ui.wait(process,pair,"Opening recorded scope changed the exact original pair.")
            keyboard.key("space")
            ui.wait(process,lambda:True if not scope_regions() and disclosure(focus=True)==control else None,
                    "Closing comparison scope did not hide qualifiers and preserve keyboard focus.")
            keyboard.key("Return")
            wait_exact_qualifiers("Reopening comparison scope lost the exact ordered qualifiers.")
            ui.wait(process,lambda:control if disclosure(focus=True)==control else None,"Reopening comparison scope lost exact keyboard focus.")
            ui.activate(process,window,keyboard,"Preview investigation")
            ui.wait(process,lambda:text("Two exact originals · No agent launched or billed · No policy changed"),"Unsent-only boundary unavailable.")
            ui.activate(process,window,keyboard,"Select Markdown")
            field=ui.wait(process,lambda:ui.field(window,"Investigation Markdown"),"Exact scoped investigation text unavailable.")
            packet=ui.value(field)
            if any(value not in packet for value in (scope["receipt"],scope["feature"],cases[0]["id"],cases[1]["id"],raw[2].decode("ascii").strip(),raw[3].decode("ascii").strip())):
                raise Failed("Unsent scoped investigation omitted exact receipt, case or source.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused("Preview investigation"),"Closing preview lost exact keyboard opener.")
            inspect_toggle("Show original passages without comparison","Compare reports")
            ui.wait(process,lambda:text("Original passages · not compared"),"Unranked fallback unavailable.")
            ui.wait(process,pair,"Unranked fallback changed or dropped original passage.")
            if ui.button(window,"Preview investigation",enabled=True) is not None:raise Failed("Unranked pair exposed an investigation action.")
            inspect_toggle("Compare reports","Show original passages without comparison")
            ui.wait(process,pair,"Reopening comparison dropped original passage.")
            ui.wait(process,lambda:text("Opposite claims about the same audience"),"Reopened comparison omitted its exact scoped heading.")
            ui.wait(process,lambda:ui.button(window,"Preview investigation",enabled=True),"Reopened scoped investigation unavailable.")
            ui.activate(process,window,keyboard,"Back to feature reports")
            ui.wait(process,lambda:focused("Inspect competing reports"),"Feature report keyboard return lost opener.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Claim comparison did not quit normally.")
        if snapshot(workspace)!=before:raise Failed("Read-only claim comparison changed durable state.")
        with owner(workspace,runtime) as send:
            cold=send("read_current_feature",scope)
            if cold.get("report_locators")!=view.get("report_locators") or cold.get("conflict")!=view.get("conflict"):
                raise Failed("Cold claim comparison changed exact scope or originals.")
            for idx,ref in enumerate(refs[2:]):
                source=send("read_evidence",{"reference":ref,"start_line":1,"end_line":1})
                if source.get("passage",{}).get("bytes")!=b64encode(raw[idx+2]).decode("ascii"):
                    raise Failed("Cold source bytes changed.")
            correction=send("add_evidence",{"caption":"Pilot report A.md","bytes":b64encode(b"Corrected report.\r\n").decode("ascii"),"replaces":refs[2]})
            if correction.get("state")!="added" or send("read_current_feature",scope)!={"state":"needs_review"}:
                raise Failed("Corrected input retained current comparison authority.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product")
            ui.activate(process,window,keyboard,"Open product features")
            ui.activate(process,window,keyboard,"Pilot guest reports")
            ui.wait(process,lambda:text("This feature needs review or is unavailable. No other record was opened."),"Corrected source did not refuse comparison.")
            if ui.button(window,"Inspect competing reports",enabled=True) is not None:raise Failed("Corrected report still exposed comparison action.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Corrected claim comparison did not quit normally.")
        after=snapshot(workspace)
        if any(after[k]!=before[k] for k in before if k!="evidence-v1.sqlite3"):
            raise Failed("Report correction changed another durable authority.")
    if snapshot(parent_workspace)!=parent_before:raise Failed("Independent claim comparison changed parent journals.")
    print("PRODUCTBRAIN_ORDINARY_CLAIM_CONFLICT_PASS",flush=True)


def qualify_measurement_watch(api,bus_error,binary,cwd,engine):
    """Actual ordinary count-watch owner UI; independent retained inputs via authenticated owner."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from datetime import timedelta
    from test_approval_owner_ipc import owner
    from engine.python.workspace_ipc import LocalPeerError
    parent_profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent_profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent_profile!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or os.geteuid()==0
            or (parent_profile/".productbrain-draft-smoke").exists()):
        raise Failed("Measurement watch requires the exact unmarked hosted owner profile.")
    def parent_snapshot():
        paths=tuple(sorted(parent_workspace.glob("*.sqlite3")))
        if not {"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}<={p.name for p in paths} or any(p.is_symlink() or not p.is_file() for p in paths):
            raise Failed("Measurement watch parent journal inventory unavailable.")
        return {p.name:p.read_bytes() for p in paths}
    parent_before=parent_snapshot()
    with TemporaryDirectory(prefix="pbw-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),
             ("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:
            raise Failed("Distinct measurement watch needs a bounded private runtime path.")
        env={**os.environ,**xdg}
        data=b"Existing paid editor access remains protected.\r\nCompleted daily count export: 100, 140, 160, 90, 105. Missing count: unknown.\r\n"
        name="Guest count review";condition="Eligible guests";outcome="Guests may comment without another paid editor seat."
        labels=["Count day "+str(i) for i in range(1,6)]+["Count unknown"]
        counts=(100,140,160,90,105,None)
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0 or (workspace/"local-approvals-v1.sqlite3").exists():
                raise Failed("Independent watch inherited approval authority.")
            case=initial["body"]["active_case"]
            case_row={"id":case,"name":name,"condition":condition,"outcome":outcome}
            saved=send("save_draft",{"revision":0,"body":{"title":"Independent count watch","active_case":case,"cases":[case_row]}})
            if saved.get("state")!="saved":raise Failed("Could not retain the exact watch qualification case.")
            scope={**{k:saved[k] for k in ("product","draft","revision","receipt")},"case_id":case}
            ref=send("add_evidence",{"caption":"Reviewed counts.md","bytes":b64encode(data).decode("ascii"),"replaces":None})["reference"]
            citation={"reference":ref,"start_line":None,"end_line":None}
            approval_request={"product":scope["product"],"draft":scope["draft"],"case_id":case,
                "draft_revision":scope["revision"],"draft_receipt":scope["receipt"],"locators":[citation],
                "metadata":{"conditions":[{"condition":condition}],"outcome":outcome,
                            "protections":{"state":"recorded","items":["Existing paid editor access remains protected."]},
                            "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},
                            "effective_from":"2020-01-01T00:00:00Z","effective_end":{"state":"open"}}}
            review=send("prepare_baseline",approval_request)
            if review.get("state")!="review_required":raise Failed("Independent exact baseline review unavailable.")
            approval=send("approve_baseline",{**approval_request,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":review["review_digest"]})
            if approval.get("state")!="recorded":raise Failed("Independent owner approval was not explicit.")
            ids=[]
            # Source and count observations are actual authenticated owner
            # prepare/retain calls, not seeded journal rows. The native watch
            # review and all episode transitions below are UI actions.
            for index,(label,count) in enumerate(zip(labels,counts)):
                start=datetime(2026,12,1,tzinfo=timezone.utc)+timedelta(days=index if index<5 else 3)
                stamp=lambda value:value.isoformat(timespec="milliseconds").replace("+00:00","Z")
                spec={**scope,"citation":citation,"measurement":{"label":label,"metric":"Comment sessions",
                    "definition":"Completed comment sessions","cohort":"Eligible guests","unit":"count",
                    "window":{"start":stamp(start),"end":stamp(start+timedelta(days=1)),"zone":"UTC","cadence":"Daily UTC"},
                    "numerator":count,"denominator":None,"suppressed":False}}
                prepared=send("prepare_local_measurement",spec)
                if prepared.get("state")!="measurement_review" or prepared.get("quote")!=data.decode("ascii"):
                    raise Failed("The exact retained count source was not independently reviewed.")
                retained=send("retain_local_measurement",{**spec,"choice":"retain_observation","review_digest":prepared["review_digest"],"attempt":uuid4().hex})
                if retained.get("state")!="measurement_retained":raise Failed("Authenticated count retention unavailable.")
                ids.append(retained["id"])
            rows=send("read_local_measurements",scope)
            if [row["id"] for row in rows.get("rows",[])]!=list(reversed(ids)) or any(not r["comparison_allowed"] for r in rows["rows"]):
                raise Failed("The six exact ordinary retained inputs were not recoverable.")
            try:send("read_measurement_watch",scope,authenticated=False)
            except (LocalPeerError,ConnectionError):pass
            else:raise Failed("Unauthenticated measurement watch read reached owner scope.")
            if send("read_measurement_watch",scope)!={"state":"measurement_watch","rule":None,"historical":False}:
                raise Failed("Independent watch was already configured.")
        paths=tuple(workspace/key for key in ("drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3","local-measurements-v1.sqlite3"))
        protected=tuple(path.read_bytes() for path in paths)
        watch_db=workspace/"local-measurement-watches-v1.sqlite3"
        if watch_db.exists():raise Failed("Unreviewed watch created a journal.")
        ui=Desktop(api,bus_error)
        def named(label,roles):
            document=ui.document(window)
            matches=[]
            for node in ui.nodes(document) if document else ():
                node.clearCache()
                if (node.getRoleName() in roles and ui.label(node)==label and all(ui.has(node,s)
                        for s in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))):matches.append(node)
            return matches[0] if len(matches)==1 else None
        def focused(label,roles):
            node=named(label,roles)
            if node is not None and all(ui.has(node,s) for s in (api.STATE_FOCUSED,api.STATE_SHOWING)):return node
            return None
        def exact_tab(label,roles):
            node=ui.tab_to(process,window,keyboard,lambda:named(label,roles),label,required=True)
            ui.wait(process,lambda:node if focused(label,roles)==node else None,
                    "Exact watch control was not focused and showing: "+label)
            return node
        def press(label):
            exact_tab(label,{"push button"})
            keyboard.key("Return")
        def field(label,value):
            roles={"entry","text"}
            node=exact_tab(label,roles)
            if ui.value(node):raise Failed("Expected empty exact watch field: "+label)
            keyboard.type(label,value,authorized_values={label:value})
            ui.wait(process,lambda:node if focused(label,roles)==node and ui.value(node)==value else None,
                    "Exact watch field lost its name, focus or value: "+label)
        def option_from_end(label,up):
            roles={"combo box","popup button"}
            exact_tab(label,roles)
            keyboard.key("End")
            for _ in range(up):keyboard.key("Up")
            keyboard.key("Tab")
        def text(label,roles=None):
            document=ui.document(window)
            for node in ui.nodes(document) if document else ():
                node.clearCache()
                if not ui.has(node,api.STATE_VISIBLE) or (roles is not None and node.getRoleName() not in roles):continue
                if ui.label(node).strip()==label:return node
                try:
                    if ui.value(node).strip()==label:return node
                except Unsupported:pass
            return None
        def require(label,roles=None):
            return ui.wait(process,lambda:text(label,roles),"Exact ordinary measurement watch wording missing.")
        def status(label):
            ui.wait(process,lambda:ui.has_status(window,label),"Exact ordinary watch status missing: "+label)
        def open_watch():
            press("Review saved case")
            option_from_end("Saved case",0)
            field("Exact citation",ref)
            press("Read case and citation")
            require("What the source says",{"heading"})
            press("Measurements")
            press("Review measurement watch")
            def heading():
                node=text("Measurement review watch",{"heading"})
                return node if node is not None and all(ui.has(node,s) for s in (api.STATE_FOCUSED,api.STATE_SHOWING)) else None
            ui.wait(process,heading,"Ordinary watch heading did not receive focus.")
        def evaluate(index,complete,message):
            option_from_end("Observation to evaluate",index)
            label="I reviewed coverage of the complete UTC period"
            node=exact_tab(label,{"check box"})
            if ui.has(node,api.STATE_CHECKED):raise Failed("Completeness should require a fresh explicit choice.")
            if complete:
                keyboard.key("space")
                ui.wait(process,lambda:node if focused(label,{"check box"})==node and ui.has(node,api.STATE_CHECKED) else None,
                        "Owner completeness choice did not retain exact focused checked state.")
            press("Evaluate retained observation")
            status(message)
        def close_to_home():
            press("Back to measurements")
            ui.wait(process,lambda:focused("Review measurement watch",{"push button"}),"Watch Back lost exact opener.")
            press("Close measurements")
            press("Return to draft")
            ui.activate(process,window,keyboard,"Home")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            open_watch()
            option_from_end("Watch basis observation",0)
            field("Open threshold","100");field("Reset threshold","100")
            reason="Investigate a complete count crossing before changing policy."
            field("Why reconsider this decision?",reason)
            press("Review count watch")
            require("Review the exact watch",{"heading"})
            require("Comment sessions · Completed comment sessions · Eligible guests")
            require("Daily UTC · 24 hours, fixed UTC period")
            require("Open when greater than 100. Reset when at most 100.")
            require(reason)
            if watch_db.exists():raise Failed("Rule review created a watch before deliberate confirmation.")
            press("Retain reviewed watch")
            status("Rule retained. No policy was changed.")
            evaluate(0,True,"Baseline recorded; waiting for a threshold crossing.")
            evaluate(1,True,"A new review episode opened.")
            evaluate(2,True,"The existing review episode remains open.")
            evaluate(3,False,"Waiting for a complete period and available count. The earlier episode is unchanged.")
            evaluate(5,True,"Waiting for a complete period and available count. The earlier episode is unchanged.")
            status("A review episode is open.")
            evaluate(3,True,"Reset condition met. Watch is ready for another crossing.")
            evaluate(4,True,"A new review episode opened.")
            close_to_home()
            require("Measurement needs review",{"heading"})
            require("Comment sessions crossed the reviewed count threshold (greater than 100).")
            require(reason)
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after active watch did not complete.")
        with owner(workspace,runtime) as send:
            cold=send("read_measurement_watch",scope).get("rule",{})
            events=cold.get("watch",{}).get("events",[])
            if ([e["state"] for e in events]!=["open","reset","open"] or events[0]["episode"]!=events[1]["episode"]
                    or events[0]["episode"]==events[2]["episode"] or {e["reasoning_ref"] for e in events}!={approval["receipt"]}
                    or [step["observation_id"] for step in cold.get("steps",[])]!=ids[:5]
                    or cold.get("status")!="active" or send("read_attention",None).get("current_measurement_watch",{}).get("episode")!=events[2]["episode"]):
                raise Failed("Cold owner did not recover two exact review episodes and linked reasoning.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            open_watch()
            status("A review episode is open.")
            require("Review episode history",{"heading"})
            press("Suspend evaluation")
            status("Watch suspended. History retained.")
            close_to_home()
            ui.wait(process,lambda:ui.button(window,"Open decision draft",enabled=True),"Home did not reopen after suspension.")
            # The actual read of Home is asynchronous. Wait for its ordinary
            # attention work region, then demand the former question is absent.
            def home_ready():
                node=text("Sources haven’t been checked yet.")
                home=text("Home",{"heading"})
                if node is not None and home is not None and ui.has(node,api.STATE_SHOWING) and ui.has(home,api.STATE_SHOWING):
                    return node
                return None
            ui.wait(process,home_ready,"Home did not expose its ordinary visible attention state.")
            if text("Measurement needs review",{"heading"}) is not None:
                raise Failed("Suspended watch remained active in Home.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after suspended watch did not complete.")
        with owner(workspace,runtime) as send:
            final=send("read_measurement_watch",scope).get("rule",{})
            if (final.get("status")!="suspended" or final.get("watch",{}).get("events")!=events
                    or send("read_attention",None).get("current_measurement_watch") is not None):
                raise Failed("Cold suspension changed episode history or retained active Home authority.")
        if tuple(path.read_bytes() for path in paths)!=protected:
            raise Failed("Watch actions changed draft, evidence, approval or retained measurement bytes.")
    if parent_snapshot()!=parent_before:
        raise Failed("Independent measurement watch changed the parent native profile.")
    print("PRODUCTBRAIN_ORDINARY_MEASUREMENT_WATCH_PASS",flush=True)

def qualify_rule_billing_relationships(api,bus_error,binary,cwd,engine):
    """Literal approved guest/billing/seat rule tracing through ordinary installed controls."""
    import json
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from test_approval_owner_ipc import owner
    parent=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or os.geteuid()==0):
        raise Failed("Billing trace requires the exact hosted ordinary owner profile.")
    def snapshot(path):
        paths=tuple(sorted(path.glob("*.sqlite3")))
        if not {"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}<={p.name for p in paths} or any(p.is_symlink() for p in paths):
            raise Failed("Billing trace lacks exact private journals.")
        return {p.name:p.read_bytes() for p in paths}
    parent_before=snapshot(parent_workspace)
    fixture=json.loads((Path(__file__).resolve().parents[1]/"tests/data/rule-billing-relationships.json").read_text())
    with TemporaryDirectory(prefix="pbr-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Billing trace private owner socket too long.")
        env={**os.environ,**xdg}
        condition=fixture["condition"];protection=fixture["protection"]
        start="2025-01-01T00:00:00Z"
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Billing trace not a fresh product.")
            cases=[{"id":initial["body"]["active_case"] if i==0 else uuid4().hex,"name":name,"condition":condition,"outcome":outcome}
                   for i,(name,outcome) in enumerate(fixture["cases"])]
            n,c,o=fixture["unrelated"];cases.append({"id":uuid4().hex,"name":n,"condition":c,"outcome":o})
            saved=send("save_draft",{"revision":0,"body":{"title":"Guest comment billing policy","active_case":cases[0]["id"],"cases":cases}})
            if saved.get("state")!="saved":raise Failed("Literal billing policy cases not retained.")
            policy_lines=[row["outcome"]+(" "+protection if i<13 else "") for i,row in enumerate(cases)]
            policy=send("add_evidence",{"caption":"Reviewed guest billing policy.md","bytes":b64encode(("\r\n".join(policy_lines)+"\r\n").encode()).decode(),"replaces":None})["reference"]
            endpoints=[]
            for i,row in enumerate(cases):
                req={"product":saved["product"],"case_id":row["id"],"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                     "locators":[{"reference":policy,"start_line":i+1,"end_line":i+1}],
                     "metadata":{"conditions":[{"condition":row["condition"]}],"outcome":row["outcome"],
                                 "protections":{"state":"recorded","items":[protection]} if i<13 else {"state":"none","items":[]},
                                 "exclusions":{"state":"none","items":[]},"questions":{"state":"unknown","items":[]},"effective_from":start,"effective_end":{"state":"open"}}}
                reviewed=send("prepare_baseline",req)
                if reviewed.get("state")!="review_required":raise Failed("Exact case baseline review missing.")
                accepted=send("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":reviewed["review_digest"]})
                if accepted.get("state")!="recorded":raise Failed("Literal reviewed case was not approved.")
                endpoints.append({"case_id":row["id"],"baseline_receipt":accepted["receipt"]})
            now=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
            for i in range(3):
                approved=send("read_baseline",{"product":saved["product"],"case_id":cases[i]["id"],"recorded_at":now,"effective_at":now})
                metadata=approved.get("selection",{}).get("metadata",{})
                if (approved.get("receipt")!=endpoints[i]["baseline_receipt"] or metadata.get("conditions")!=[{"condition":condition}]
                        or metadata.get("protections")!={"state":"recorded","items":[protection]} or metadata.get("outcome")!=cases[i]["outcome"]):
                    raise Failed("Rule, billing and seat protections were not independently approved.")
            edge_defs=[(1,0,fixture["reasons"][0]),*((0,i,fixture["reasons"][i]) for i in range(1,13)),*fixture["additional"]]
            lines=[cases[a]["name"]+" depends on "+cases[b]["name"]+": "+reason for a,b,reason in edge_defs]
            ref=send("add_evidence",{"caption":"Reviewed rule and billing dependencies.md","bytes":b64encode(("\r\n".join(lines)+"\r\n").encode()).decode(),"replaces":None})["reference"]
            before_edges=snapshot(workspace)
            receipt_ids=[]
            for i,(a,b,reason) in enumerate(edge_defs):
                req={"product":saved["product"],"source":endpoints[a],"target":endpoints[b],"kind":"DEPENDS_ON","wording":lines[i],
                     "citation":{"reference":ref,"start_line":i+1,"end_line":i+1},"effective_from":start,"effective_end":{"state":"open"}}
                reviewed=send("prepare_relationship",req)
                if reviewed.get("state")!="review_required":raise Failed("Exact directed dependency not reviewable.")
                accepted=send("approve_relationship",{**req,"choice":"approve_dependency","attempt":uuid4().hex,"review_digest":reviewed["review_digest"]})
                if accepted.get("state")!="recorded":raise Failed("Explicit owner dependency was not recorded.")
                receipt_ids.append(accepted["receipt"])
            if any(snapshot(workspace)[key]!=value for key,value in before_edges.items()):raise Failed("Directed admission modified case policy or original evidence.")
            incompatible={**req,"source":endpoints[0],"target":endpoints[13]}
            if send("prepare_relationship",incompatible)!={"state":"unavailable"}:
                raise Failed("Unrelated account cancellation was admitted despite conflicting customer conditions.")
            context=send("list_relationship_context",{"product":saved["product"]})
            choices={r["case_id"]:i+1 for i,r in enumerate(context.get("cases",[]))}
            if not all(row["id"] in choices for row in cases):raise Failed("Exact case selector omitted an approved case.")
            def graph(index):
                result=send("prepare_relationship_view",{"product":saved["product"],**endpoints[index]})
                if result.get("state")!="relationship_view":raise Failed("Exact owner graph scope unavailable.")
                return {"scope":result["scope"],"root":result["root"],"cursor":None,"limit":4}
            rule_query=graph(0)
            pages=[send("read_relationship_page",rule_query)]
            for _ in range(3):pages.append(send("read_relationship_page",{**rule_query,"cursor":pages[-1]["next"]}))
            assert_edges=[p["hops"][0]["id"] for page in pages for p in page["paths"]]
            if (assert_edges!=receipt_ids[:13] or [p["omitted"] for p in pages]!=[9,5,1,0]
                    or len({n["id"] for p in pages for n in p["nodes"]})!=13 or any(p["mode"]!="direct_only" for p in pages)):
                raise Failed("Literal rule graph did not contain exactly its declared high-degree direct cycle.")
            seat_query=graph(2);seat_page=send("read_relationship_page",seat_query)
            if [p["hops"][0]["id"] for p in seat_page["paths"]]!=[receipt_ids[i] for i in (2,13,14)]:
                raise Failed("Seat root lacked the exact rule and explicit billing links.")
            if (send("read_relationship_page",{**rule_query,"root":seat_query["root"]})!={"state":"unavailable"}
                    or send("read_relationship_page",{**rule_query,"scope":{**rule_query["scope"],"product":"f"*32}})!={"state":"unavailable"}):
                raise Failed("Foreign product or mismatched root token was accepted.")
            if send("read_relationship_page",{**rule_query,"cursor":"4."+"a"*64})!={"state":"unavailable"}:
                raise Failed("Foreign continuation was accepted.")
            if send("read_relationship_page",graph(13)).get("paths")!=[]:
                raise Failed("Unrelated cancellation was inferred into billing dependency.")
        def expected_controls(owner_pages):
            names={node["id"]:node["label"] for page in owner_pages for node in page["nodes"]}
            return tuple(label for page in owner_pages for path in page["paths"] for edge in path["hops"]
                         for label in (names[edge["from"]],names[edge["to"]],"Read exact evidence"))
        rule_expected=expected_controls(pages)
        seat_expected=expected_controls([seat_page])
        rule_cycle=(cases[1]["name"],cases[0]["name"],"Read exact evidence",cases[0]["name"],cases[1]["name"],"Read exact evidence",cases[0]["name"],cases[2]["name"],"Read exact evidence")
        literal_seat=(cases[0]["name"],cases[2]["name"],"Read exact evidence",cases[2]["name"],cases[1]["name"],"Read exact evidence",cases[1]["name"],cases[2]["name"],"Read exact evidence")
        if rule_expected[:9]!=rule_cycle or seat_expected!=literal_seat:
            raise Failed("Authenticated exact owner pages omitted literal rule/billing/seat semantics.")
        protected=snapshot(workspace)
        ui=Desktop(api,bus_error)
        def doc():return ui.document(window)
        def words(node):
            try:return " ".join(ui.value(node).split())
            except Unsupported:return ui.label(node)
        def show(label):
            def locate():
                document=doc()
                for node in ui.nodes(document) if document else ():
                    node.clearCache()
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    if ui.label(node)==label or words(node)==label:return node
                    if node.getRoleName() in {"paragraph","static","text","label","status bar","heading"}:
                        parts=[words(item) for item in ui.nodes(node) if item!=node and item.getChildCount()==0 and ui.has(item,api.STATE_VISIBLE)]
                        if " ".join(" ".join(parts).split())==label:return node
                return None
            return ui.wait(process,locate,"Exact rule billing display missing: "+label)
        def focus(label):
            def locate():
                node=ui.button(window,label,enabled=True)
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
                return None
            try:
                return ui.wait(process,locate,"Rule billing keyboard focus did not return: "+label)
            except Failed:
                root=doc()
                diagnostics=[]
                for node in ui.nodes(root) if root else ():
                    node.clearCache()
                    if ui.label(node)==label:
                        diagnostics.append((node.getRoleName(), *(ui.has(node,state) for state in
                            (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSED,api.STATE_SHOWING))))
                print(f"Rule billing exact focus diagnostic: role/visible/sensitive/focused/showing {diagnostics[:8]}",flush=True)
                raise
        def choose(index):
            def control():
                root=doc()
                nodes=[]
                for node in ui.nodes(root) if root else ():
                    if node.getRoleName() not in {"combo box","popup button"}:continue
                    node.clearCache()
                    if ui.label(node)=="Accepted case to explore" and all(ui.has(node,state) for state in
                            (api.STATE_FOCUSABLE,api.STATE_VISIBLE,api.STATE_SENSITIVE)):nodes.append(node)
                return nodes[0] if len(nodes)==1 else None
            ui.tab_to(process,window,keyboard,control,"Accepted case to explore",required=True)
            keyboard.key("End")
            for _ in range(len(choices)-choices[cases[index]["id"]]):keyboard.key("Up")
            keyboard.key("Tab")
            ui.activate(process,window,keyboard,"Explore relationships")
            show("Relationship paths")
            # The closed native select may preserve an earlier choice. Prove
            # the actual resulting root by the complete visible paragraph,
            # including the nested strong label, not merely a matching count.
            show("Selected: "+cases[index]["name"]+" · Accepted behavior")
        def ordered():
            root=doc()
            return ui.find(root,"Ordered relationship paths",{"list"}) if root else None
        def controls():
            region=ordered()
            if region is None:return None
            labels=[]
            for node in ui.nodes(region):
                if node.getRoleName() not in {"push button","toggle button"}:continue
                node.clearCache()
                if all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):
                    labels.append(ui.label(node))
            return tuple(labels)
        def exact_controls(expected,phase):
            def exact():
                current=controls()
                return current if current==expected else None
            try:return ui.wait(process,exact,"Literal billing exact ordered controls missing: "+phase)
            except Failed:
                current=controls();counts={"push button":0,"toggle button":0};region=ordered()
                for node in ui.nodes(region) if region else ():
                    role=node.getRoleName()
                    if role in counts:
                        node.clearCache()
                        if all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):counts[role]+=1
                print("Literal billing controls diagnostic: phase="+phase+"; roles="+str(counts)+
                      "; expected="+str(len(expected))+"; observed="+str(len(current) if current is not None else None)+
                      "; exact-prefix="+str(current is not None and current==expected[:len(current)]),flush=True)
                raise
        def citation(position,line,expected):
            exact_controls(expected,"before citation")
            def target():
                region=ordered()
                hits=[]
                for node in ui.nodes(region) if region else ():
                    if node.getRoleName() not in {"push button","toggle button"}:continue
                    node.clearCache()
                    if ui.label(node)=="Read exact evidence" and all(ui.has(node,state) for state in
                            (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):hits.append(node)
                return hits[position] if len(hits)==len(expected)//3 else None
            opener=ui.tab_to(process,window,keyboard,target,"exact directed path citation",required=True)
            def focused():
                current=target()
                if current is not None:
                    current.clearCache()
                    if current==opener and ui.has(current,api.STATE_FOCUSED) and ui.has(current,api.STATE_SHOWING):return current
                return None
            ui.wait(process,focused,"Exact billing citation did not receive showing focus.")
            keyboard.key("Return")
            show("Reviewed rule and billing dependencies.md")
            def quote():
                root=doc()
                regions=[node for node in ui.nodes(root) if ui.label(node)=="Exact original dependency citation" and ui.has(node,api.STATE_VISIBLE)] if root else []
                if len(regions)!=1:return None
                node=regions[0]
                leaves=(words(item) for item in ui.nodes(node) if item!=node and item.getChildCount()==0 and ui.has(item,api.STATE_VISIBLE))
                return node if line in (words(node)," ".join(" ".join(leaves).split())) else None
            ui.wait(process,quote,"Exact original billing dependency source wording missing.")
            ui.activate(process,window,keyboard,"Back to relationship paths")
            def returned():
                current=target()
                if current is not None:
                    current.clearCache()
                    if ui.has(current,api.STATE_FOCUSED) and ui.has(current,api.STATE_SHOWING):return current
                return None
            ui.wait(process,returned,"Exact billing citation opener did not regain keyboard focus.")
            exact_controls(expected,"after citation return")
        with launched(binary,cwd,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product");ui.activate(process,window,keyboard,"Open product relationships")
            choose(0);show("4 loaded paths · 4 loaded records · Incomplete view · 9 omitted from this page.")
            show("Inferred paths are disabled. This view does not infer downstream impact.")
            baseline=exact_controls(rule_expected[:12],"initial exact cycle and seat branch")
            citation(0,lines[0],baseline);citation(1,lines[1],baseline)
            ui.activate(process,window,keyboard,"Show graph with paths");show("Graph: 4 records · 4 directed connections.")
            exact_controls(baseline,"graph/list parity")
            for count,omitted in ((8,5),(12,1)):
                ui.activate(process,window,keyboard,"Load more paths")
                show(f"{count} loaded paths · {count} loaded records · Incomplete view · {omitted} omitted from this page.")
                show(f"Graph: {count} records · {count} directed connections.")
                focus("Load more paths")
                current=exact_controls(rule_expected[:count*3],f"exact expansion to {count}")
                if current[:12]!=baseline:raise Failed("Rule expansion duplicated or lost ordered paths.")
            expanded=exact_controls(rule_expected[:36],"final twelve exact paths")
            ui.activate(process,window,keyboard,"Hide graph");focus("Show graph with paths")
            exact_controls(expanded,"list parity after graph hide")
            ui.activate(process,window,keyboard,"Back to previous view");focus("Explore relationships")
            choose(2);show("3 loaded paths · 3 loaded records · 0 omitted from this page.")
            seat=exact_controls(seat_expected,"selected seat and both billing links")
            citation(1,lines[13],seat);citation(2,lines[14],seat)
            ui.activate(process,window,keyboard,"Back to previous view");focus("Explore relationships")
            choose(13);show("0 loaded paths · 1 loaded record · 0 omitted from this page.")
            show("No paths are recorded in this scope.")
            if ordered() is not None:raise Failed("Unrelated cancellation retained prior exact path list.")
            ui.activate(process,window,keyboard,"Back to previous view");choose(0)
            show("4 loaded paths · 4 loaded records · Incomplete view · 9 omitted from this page.")
            exact_controls(baseline,"return to exact rule")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Rule trace quit failed.")
        if snapshot(workspace)!=protected:raise Failed("Rule trace modified approved policy or source journals.")
        with owner(workspace,runtime) as send:
            cold=graph(0)
            if send("read_relationship_page",cold)["paths"]!=pages[0]["paths"]:raise Failed("Cold rule path identity changed.")
            for i,receipt in enumerate(receipt_ids):
                scope=cold if i<13 else graph(2)
                pin=send("read_relationship_citation",{"scope":scope["scope"],"root":scope["root"],"receipt":receipt})
                proof=pin.get("proof",{})
                if (proof.get("reference"),proof.get("start_line"),proof.get("end_line"))!=(ref,i+1,i+1):raise Failed("Cold billing exact source locator changed.")
                raw=send("read_evidence",{"reference":ref,"start_line":i+1,"end_line":i+1})
                if raw.get("passage",{}).get("bytes")!=b64encode((lines[i]+"\r\n").encode()).decode():raise Failed("Cold original billing quote bytes changed.")
            old=send("read_relationship_page",cold)
            corrected=send("add_evidence",{"caption":"Reviewed correction of billing dependencies.md","bytes":b64encode(b"Reconsider the declared dependencies.").decode(),"replaces":ref})
            if corrected.get("state")!="added" or send("read_relationship_page",{**cold,"cursor":old["next"]})!={"state":"unavailable"}:raise Failed("Corrected billing source permitted prior continuation.")
            withheld=send("read_relationship_page",graph(0))
            if withheld.get("paths")!=[] or withheld.get("omitted")!=13 or not withheld.get("incomplete"):raise Failed("Corrected billing relation remained current.")
        corrected=snapshot(workspace)
        if any(corrected[key]!=value for key,value in protected.items() if key!="evidence-v1.sqlite3"):raise Failed("Billing correction altered approved policy or edge history.")
        with launched(binary,cwd,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Product");ui.activate(process,window,keyboard,"Open product relationships")
            choose(0);show("0 loaded paths · 1 loaded record · Incomplete view · 13 omitted from this page.")
            show("No paths are visible in this incomplete result.")
            if ordered() is not None:raise Failed("Stale billing paths remain visible.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Corrected rule trace quit failed.")
        if snapshot(workspace)!=corrected:raise Failed("Cold corrected rule trace altered exact journals.")
    if snapshot(parent_workspace)!=parent_before:raise Failed("Literal billing witness modified its ordinary parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_RULE_BILLING_RELATIONSHIPS_PASS",flush=True)


def qualify_feature_approved_retrieval(api,bus_error,binary,cwd,engine):
    """Separate ordinary approved feature scope; rank admitted pins before limit."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from test_approval_owner_ipc import owner
    from engine.python.workspace_ipc import LocalPeerError
    profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd.resolve()/"data" or
            engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or
            (profile/".productbrain-draft-smoke").exists()):
        raise Failed("Scoped feature retrieval requires exact unmarked hosted profile.")
    def journals(path):
        return {p.name:p.read_bytes() for p in sorted(path.glob("*.sqlite3"))}
    parent_before=journals(parent)
    with TemporaryDirectory(prefix="pbv-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
            ("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Scoped retrieval exceeds private socket path.")
        env={**os.environ,**xdg}
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Expected independent fresh draft.")
            cases=[{"id":initial["body"]["active_case"],"name":"General guest","condition":"Guest","outcome":"Guests may comment"},
                   {"id":uuid4().hex,"name":"Enterprise exception","condition":"Enterprise guest","outcome":"Enterprise approval required"}]
            saved=send("save_draft",{"revision":0,"body":{"title":"Scoped retrieval","active_case":cases[0]["id"],"cases":cases}})
            if saved["state"]!="saved":raise Failed("Scoped retrieval seed did not save.")
            def add(caption,raw):
                result=send("add_evidence",{"caption":caption,"bytes":b64encode(raw).decode("ascii"),"replaces":None})
                if result["state"]!="added":raise Failed("Exact retrieval source did not retain.")
                return result["reference"]
            general=[add(f"General {i:02d}.md",b"Guest only.\r\n") for i in range(13)]
            winner=add("Exact late safeguard.md",b"Outside the pin: secret.\r\nGuest safeguard safeguard.\r\n")
            general.append(winner)
            narrow=[add(f"Enterprise {i:02d}.md",b"Guest guest guest safeguard safeguard safeguard.\r\n") for i in range(13)]
            outside=add("Unrelated high score.md",b"Guest guest guest safeguard safeguard safeguard.\r\n")
            endpoints=[]
            for idx,refs in enumerate((general,narrow)):
                case=cases[idx]
                request={"product":saved["product"],"case_id":case["id"],"draft":saved["draft"],
                    "draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                    "locators":[{"reference":ref,"start_line":2 if ref==winner else None,"end_line":2 if ref==winner else None} for ref in refs],
                    "metadata":{"conditions":[{"role":"guest"} if idx==0 else {"role":"guest","plan":"enterprise"}],
                        "outcome":case["outcome"],"protections":{"state":"none","items":[]},"exclusions":{"state":"none","items":[]},
                        "questions":{"state":"unknown","items":[]},"effective_from":"2020-01-01T00:00:00Z","effective_end":{"state":"open"}}}
                reviewed=send("prepare_baseline",request)
                if reviewed["state"]!="review_required":raise Failed("Exact scoped references did not enter owner review.")
                approved=send("approve_baseline",{**request,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":reviewed["review_digest"]})
                if approved["state"]!="recorded":raise Failed("Exact scoped reference approval not recorded.")
                endpoints.append({"case_id":case["id"],"baseline_receipt":approved["receipt"]})
            # A reviewed feature requires no invented observational reports.
            membership={"product":saved["product"],"title":"Scoped guest feature","general":endpoints[0],"exception":endpoints[1],"reports":[]}
            review=send("prepare_feature",membership)
            if review["state"]!="review_required":raise Failed("Explicit scoped feature membership unavailable.")
            feature=send("approve_feature",{**membership,"choice":"approve_feature_membership","attempt":uuid4().hex,"review_digest":review["review_digest"]})
            if feature["state"]!="recorded" or feature["selection"]["comparison"]!={"state":"no_reports","policy_changed":False}:
                raise Failed("Scoped feature did not retain explicit no-report membership.")
            scope={"product":saved["product"],"feature":feature["feature"],"receipt":feature["receipt"],"case_id":cases[0]["id"],"query":"guest safeguard"}
            found=send("search_feature_approved_passages",scope)
            if (found.get("state")!="feature_passage_matches" or found["withheld_cases"]!=1 or not found["truncated"] or
                    len(found["hits"])!=12 or found["hits"][0]["reference"]!=winner or found["hits"][0]["start_line"]!=2 or
                    any(hit["case_id"]!=cases[0]["id"] or hit["reference"] not in general for hit in found["hits"])):
                raise Failed("Actual owner rank did not keep late admissible exact passage.")
            if send("search_feature_approved_passages",{**scope,"product":"f"*32})!={"state":"unavailable"} or send("search_feature_approved_passages",{**scope,"case_id":"f"*32})!={"state":"unavailable"}:
                raise Failed("Scoped retrieval admitted wrong identity.")
            try:send("search_feature_approved_passages",scope,authenticated=False)
            except (LocalPeerError,ConnectionError):pass
            else:raise Failed("Unauthenticated recipient accessed approved scoped search.")
        before=journals(workspace);ui=Desktop(api,bus_error)
        def open_search(process,window,keyboard):
            ui.activate(process,window,keyboard,"Product")
            ui.activate(process,window,keyboard,"Open product features")
            ui.activate(process,window,keyboard,"Scoped guest feature")
            ui.activate(process,window,keyboard,"Search reviewed feature evidence")
        def scope_control(window):
            doc=ui.document(window)
            return ui.find(doc,"Recorded case scope",{"combo box","popup button"}) if doc else None
        first="Read approved passage 1: Exact late safeguard.md"
        expected_labels=[f"Read approved passage {index}: {hit['caption']}" for index,hit in enumerate(found["hits"],1)]
        # Reopen the ordinary installed renderer from cold twice, using the
        # same exact recorded scope and citation; neither run may write.
        for _launch in range(2):
            with launched(binary,root,env=env) as process:
                window,keyboard=enter(ui,process);open_search(process,window,keyboard)
                ui.tab_to(process,window,keyboard,lambda:scope_control(window),"Recorded case scope",required=True)
                keyboard.key("Down");keyboard.key("Tab")
                ui.fill(process,window,keyboard,"Terms in reviewed evidence",scope["query"],authorized_values={"Terms in reviewed evidence":scope["query"]},required=True)
                ui.activate(process,window,keyboard,"Find reviewed passages")
                ui.wait(process,lambda:ui.has_status(window,"Showing the 12 highest-ranked matching approved passages."),"Admitted scoped rank did not expose explicit limit.")
                ui.wait(process,lambda:ui.button(window,first,enabled=True),"Late admissible exact source did not rank first.")
                def visible_matches():
                    doc=ui.document(window)
                    region=next((node for node in ui.nodes(doc) if ui.label(node)=="Reviewed feature evidence search"
                                 and ui.has(node,api.STATE_VISIBLE)),None) if doc else None
                    if region is None:return None
                    labels=[ui.label(node) for node in ui.nodes(region) if node.getRoleName()=="push button"
                            and ui.has(node,api.STATE_VISIBLE) and ui.label(node).startswith("Read approved passage ")]
                    return labels if len(labels)==12 else None
                labels=ui.wait(process,visible_matches,"Exact native reviewed results were incomplete.")
                if sorted(labels)!=sorted(expected_labels):
                    raise Failed("Displayed ranked approved passages differ from the exact authenticated result.")
                if any("Enterprise" in label or "Unrelated" in label for label in labels):
                    raise Failed("Narrower or unrelated scope displaced applicable general passages.")
                ui.activate(process,window,keyboard,first)
                def original():
                    doc=ui.document(window)
                    node=ui.find(doc,"Exact approved search passage text",{"region","landmark","panel","section"}) if doc else None
                    if node is None:return None
                    expected="Guest safeguard safeguard."
                    try:
                        if " ".join(ui.value(node).split())==expected:return node
                    except Unsupported:pass
                    return node if ui.visible_exact_text(node,expected) is not None else None
                ui.wait(process,original,"Scoped ranked result did not open exact approved span.")
                keyboard.key("Escape")
                def focused():
                    node=ui.button(window,first,enabled=True)
                    if node is not None:
                        node.clearCache()
                        if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
                    return None
                ui.wait(process,focused,"Returning from approved passage lost exact result opener.")
                ui.activate(process,window,keyboard,"Close reviewed evidence search")
                ui.activate(process,window,keyboard,"Quit")
                if process.wait(timeout=9)!=0:raise Failed("Scoped retrieval quit failed.")
            if journals(workspace)!=before:raise Failed("Ordinary scoped retrieval changed saved records.")
        with owner(workspace,runtime) as send:
            if send("search_feature_approved_passages",scope)!=found:raise Failed("Cold scoped rank changed.")
            if send("search_feature_approved_passages",{**scope,"query":"secret"})["hits"]:
                raise Failed("Search read wording outside approved pin.")
            narrower=send("search_feature_approved_passages",{**scope,"case_id":cases[1]["id"]})
            if narrower.get("withheld_cases")!=0 or not narrower.get("truncated") or any(
                    hit["case_id"]!=cases[1]["id"] or hit["reference"] not in narrow or hit["reference"]==outside for hit in narrower.get("hits",[])):
                raise Failed("Narrow accepted scope did not admit its exact higher ranking pins.")
            corrected=send("add_evidence",{"caption":"Corrected scope.md","bytes":b64encode(b"Correction.").decode("ascii"),"replaces":winner})
            if corrected["state"]!="added" or send("search_feature_approved_passages",scope)!={"state":"unavailable"}:
                raise Failed("Corrected basis retained stale scope rank.")
        after=journals(workspace)
        if set(after)!=set(before) or any(after[name]!=raw for name,raw in before.items() if name!="evidence-v1.sqlite3"):
            raise Failed("Scoped exact correction changed draft or approval.")
    if journals(parent)!=parent_before:raise Failed("Scoped retrieval changed parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_FEATURE_APPROVED_RETRIEVAL_PASS",flush=True)


def qualify_fixed_case_matrix(api,bus_error,binary,cwd,engine):
    """Ordinary semantic comparison of four real saved cases, no effect inference."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from hashlib import sha256
    from test_approval_owner_ipc import owner
    parent_profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent_profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent_profile!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent_profile/".productbrain-draft-smoke").exists()):
        raise Failed("Fixed matrix requires the exact disposable unmarked owner profile.")
    import stat
    def snapshot(workspace):
        # Both scopes are disposable and no writer should remain at these
        # cold boundaries. Include all persistent entries, including sidecars
        # and the empty writer lock, not only the primary SQLite files.
        entries={};total=0
        for path in sorted(workspace.rglob("*")):
            relative=str(path.relative_to(workspace))
            info=path.lstat()
            if path.is_symlink() or info.st_uid!=os.geteuid() or path.name.startswith(".productbrain.owner"):
                raise Failed("Unexpected or still-active matrix workspace entry.")
            if stat.S_ISDIR(info.st_mode):entries[relative]=("directory",stat.S_IMODE(info.st_mode));continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>64*1024*1024:
                raise Failed("Unexpected matrix workspace file.")
            total+=info.st_size
            if total>128*1024*1024 or len(entries)>256:raise Failed("Matrix witness snapshot exceeded its disposable bound.")
            entries[relative]=("file",stat.S_IMODE(info.st_mode),path.read_bytes())
        required={"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}
        if not required<=set(entries) or any(entries[name][0]!="file" or not entries[name][2] for name in required):
            raise Failed("The expected exact matrix journals are absent.")
        return entries
    parent_before=snapshot(parent_workspace)
    with TemporaryDirectory(prefix="pbx-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
              ("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Fixed matrix profile exceeds private socket path.")
        env={**os.environ,**xdg}
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0 or (workspace/"local-approvals-v1.sqlite3").exists():
                raise Failed("Fixed matrix profile inherited prior approval.")
            ids=[initial["body"]["active_case"],uuid4().hex,uuid4().hex,uuid4().hex]
            cases=[
                {"id":ids[0],"name":"New guest invitation","condition":"New guest invitation","outcome":"Guest comments without another paid seat"},
                {"id":ids[1],"name":"Earlier invitation","condition":"Older invitation","outcome":None},
                {"id":ids[2],"name":"Paid editor","condition":"Existing paid editor","outcome":"Keep editing access"},
                {"id":ids[3],"name":"Paid viewer","condition":"Existing paid viewer","outcome":"Keep viewing access"}]
            body={"title":"Guest comment review","active_case":ids[0],"cases":cases}
            saved=send("save_draft",{"revision":0,"body":body})
            if saved.get("state")!="saved":raise Failed("Fixed matrix draft could not be saved.")
            proofs={}
            for index,protection in ((0,"No extra paid seat"),(2,"Existing paid editor access stays"),(3,"Existing paid viewer access stays")):
                case=cases[index]
                raw=(case["name"]+" reviewed source.\r\n"+case["outcome"]+".\r\n").encode("ascii")
                added=send("add_evidence",{"caption":case["name"]+".md","bytes":b64encode(raw).decode("ascii"),"replaces":None})
                if added.get("state")!="added":raise Failed("Fixed matrix exact source retention failed.")
                reference=added["reference"]
                req={"product":saved["product"],"draft":saved["draft"],"case_id":case["id"],"draft_revision":saved["revision"],
                     "draft_receipt":saved["receipt"],"locators":[{"reference":reference,"start_line":2,"end_line":2}],
                     "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                       "protections":{"state":"recorded","items":[protection]},"exclusions":{"state":"none","items":[]},
                       "questions":{"state":"unknown","items":[]},"effective_from":"2026-12-20T16:00:00Z","effective_end":{"state":"open"}}}
                review=send("prepare_baseline",req)
                if review.get("state")!="review_required":raise Failed("Fixed matrix owner review was not prepared.")
                accepted=send("approve_baseline",{**req,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":review["review_digest"]})
                if accepted.get("state")!="recorded":raise Failed("Fixed matrix separate exact approval was not recorded.")
                proofs[index]=(reference,accepted["receipt"],(case["outcome"]+".\r\n").encode("ascii"))
            proposed="Guest comments and reacts without another paid seat"
            body["cases"][0]["outcome"]=proposed
            current=send("save_draft",{"revision":saved["revision"],"body":body})
            if current.get("state")!="saved":raise Failed("Fixed matrix current proposal did not save.")
            query={**{key:current[key] for key in ("product","draft","revision","receipt")},"case_id":ids[0],
                   "baseline_receipt":proofs[0][1],"view":"fixed_matrix"}
            matrix=send("read_other_saved_cases",query)
            if (matrix.get("state")!="fixed_case_matrix" or matrix.get("total")!=4
                    or [row.get("case_id") for row in matrix.get("rows",[])]!=ids
                    or [row.get("state") for row in matrix["rows"]]!=["compared","unknown","compared","compared"]
                    or [matrix["rows"][idx]["outcome"]["status"] for idx in (0,2,3)]!=["outcome_changed","outcome_unchanged","outcome_unchanged"]
                    or any(matrix["rows"][idx]["approval"]["receipt"]!=proofs[idx][1]
                           or matrix["rows"][idx]["pins"][0]["digest"]!=sha256(proofs[idx][2]).hexdigest() for idx in (0,2,3))
                    or "approval" in matrix["rows"][1] or matrix["rows"][1]["proposal"]["outcome"] is not None):
                raise Failed("Fixed matrix exact four-case scope did not preserve unknown or distinct reviewed receipts.")
        protected=snapshot(workspace)
        ui=Desktop(api,bus_error)
        def read_only_open(process,window,keyboard):
            ui.activate(process,window,keyboard,"Review saved case")
            def case_control():
                doc=ui.document(window)
                nodes=[node for node in ui.nodes(doc) if node.getRoleName() in {"combo box","popup button"} and ui.label(node)=="Saved case"
                       and all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if doc else []
                return nodes[0] if len(nodes)==1 else None
            selected=ui.tab_to(process,window,keyboard,case_control,"Saved case",required=True)
            def case_focused():
                node=case_control()
                if node is not None and node==selected:
                    node.clearCache()
                    if all(ui.has(node,state) for state in (api.STATE_FOCUSED,api.STATE_SHOWING)):return node
                return None
            ui.wait(process,case_focused,"The selected case control was not visibly focused.")
            keyboard.key("Down");keyboard.key("Tab")
            reference=proofs[0][0]
            ui.fill(process,window,keyboard,"Exact citation",reference,authorized_values={"Exact citation":reference})
            ui.activate(process,window,keyboard,"Read case and citation")
            ui.activate(process,window,keyboard,"Compare with approved baseline")
            ui.activate(process,window,keyboard,"Compare other saved cases")
            ui.activate(process,window,keyboard,"Show fixed comparison table")
        def table(window):
            doc=ui.document(window)
            return ui.find(doc,"Saved cases, approved and proposed",{"table"}) if doc else None
        def exact(table_node,expected):
            if table_node is None:return None
            for node in ui.nodes(table_node):
                node.clearCache()
                if not ui.has(node,api.STATE_VISIBLE):continue
                if ui.label(node)==expected:return node
                try:
                    if " ".join(ui.value(node).split())==expected:return node
                except Unsupported:pass
            return None
        def require(process,window,value):
            ui.wait(process,lambda:exact(table(window),value),"Native fixed matrix omitted exact saved wording or boundary.")
        def row_cells(table_node,title):
            if table_node is None:return None
            # Prefer the actual accessible table interface when exposed;
            # otherwise require the exact semantic row and its three cells.
            try:
                interface=table_node.queryTable()
                if interface.nColumns==3 and 4<=interface.nRows<=6:
                    hits=[]
                    for index in range(interface.nRows):
                        cells=tuple(interface.getAccessibleAt(index,column) for column in range(3))
                        if all(cell is not None for cell in cells) and exact(cells[0],title) is not None:hits.append(cells)
                    if len(hits)==1:return hits[0]
            except (NotImplementedError,AttributeError,RuntimeError,bus_error):
                pass
            hit=[]
            for row in ui.nodes(table_node):
                if row.getRoleName() not in {"table row","row"} or not ui.has(row,api.STATE_VISIBLE):continue
                cells=[node for node in ui.nodes(row) if node.getRoleName() in {"table cell","table row header","row header","cell"}
                       and ui.has(node,api.STATE_VISIBLE)]
                if len(cells)==3 and exact(cells[0],title) is not None:hit.append(tuple(cells))
            return hit[0] if len(hit)==1 else None
        def activate_visible(process,window,keyboard,label):
            target=ui.tab_to(process,window,keyboard,lambda:ui.button(window,label,enabled=True),label,required=True)
            def focused():
                node=ui.button(window,label,enabled=True)
                if node is not None and node==target:
                    node.clearCache()
                    if all(ui.has(node,state) for state in (api.STATE_FOCUSED,api.STATE_SHOWING,api.STATE_SENSITIVE)):return node
                return None
            ui.wait(process,focused,"Exact matrix control was not visibly focused.")
            keyboard.key("Return")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            read_only_open(process,window,keyboard)
            ui.wait(process,lambda:table(window),"Ordinary fixed semantic table was not exposed.")
            for value in ("Customer case","Approved behavior","Saved proposal","New guest invitation","Earlier invitation",
                          "Paid editor","Paid viewer","Outcome wording changed","Existing behavior unknown",
                          "Outcome wording unchanged; applicability unverified",proposed,"No extra paid seat",
                          "Existing paid editor access stays","Existing paid viewer access stays","Outcome not recorded"):
                require(process,window,value)
            # Observe the actual geometry of the same exact value pair at
            # both real client widths. A CSS assertion or tiny screenshot by
            # itself does not establish the installed layout.
            def pair_geometry(width,stacked):
                keyboard.check()
                geometry=dict(line.split("=",1) for line in x11("getwindowgeometry","--shell",keyboard.id).splitlines() if "=" in line)
                node=table(window)
                if geometry.get("WINDOW")!=keyboard.id or geometry.get("WIDTH")!=str(width) or node is None:return None
                _,_,table_width,_=tuple(node.queryComponent().getExtents(api.DESKTOP_COORDS))
                cells=row_cells(node,"New guest invitation")
                if cells is None or not 0<table_width<=width:return None
                if exact(cells[1],"Guest comments without another paid seat") is None or exact(cells[2],proposed) is None:return None
                # Geometry is on the exact associated semantic cells, not an
                # arbitrary text node with the same wording elsewhere.
                try:
                    ax,ay,aw,ah=tuple(cells[1].queryComponent().getExtents(api.DESKTOP_COORDS))
                    px,py,pw,ph=tuple(cells[2].queryComponent().getExtents(api.DESKTOP_COORDS))
                except (NotImplementedError,AttributeError,RuntimeError,bus_error):return None
                if min(aw,ah,pw,ph)<=0 or max(abs(ax),abs(ay),abs(px),abs(py))>10000:return None
                if stacked:
                    return node if abs(ax-px)<=12 and py>=ay+ah-1 else None
                return node if px>ax+20 and abs(py-ay)<=4 else None
            keyboard.check();x11("windowsize",keyboard.id,"1200","800")
            ui.wait(process,lambda:pair_geometry(1200,False),"Native comparison did not align the exact desktop value columns.")
            keyboard.check();x11("windowsize",keyboard.id,"320","800")
            ui.wait(process,lambda:pair_geometry(320,True),"Native comparison did not stack the exact value pair at 320px.")
            for value in ("New guest invitation","Earlier invitation","Paid editor","Paid viewer","No extra paid seat"):require(process,window,value)
            opener="Read approved source 1 for Paid viewer"
            activate_visible(process,window,keyboard,opener)
            def source_text():
                document=ui.document(window)
                if document is None:return None
                node=next((candidate for candidate in ui.nodes(document) if ui.label(candidate)=="Exact comparison source" and ui.has(candidate,api.STATE_VISIBLE)),None)
                if node is None:return None
                expected=proofs[3][2].decode().strip()
                if exact(node,expected) is not None:return node
                try:return node if ui.value(node).strip()==expected else None
                except Unsupported:return None
            ui.wait(process,source_text,"The native matrix did not open the exact original source.")
            keyboard.key("Escape")
            def focus(label):
                node=ui.button(window,label,enabled=True)
                if node is not None:
                    node.clearCache()
                    if all(ui.has(node,state) for state in (api.STATE_FOCUSED,api.STATE_SHOWING)):return node
                return None
            ui.wait(process,lambda:focus(opener),"Closing source lost the exact case citation opener.")
            activate_visible(process,window,keyboard,"Close comparison table")
            ui.wait(process,lambda:focus("Show fixed comparison table"),"Closing fixed table lost its opener.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Fixed matrix ordinary quit failed.")
        if snapshot(workspace)!=protected:raise Failed("Native fixed matrix changed saved approval or evidence.")
        with owner(workspace,runtime) as send:
            if send("read_other_saved_cases",query)!=matrix:raise Failed("Cold exact matrix changed.")
            original=send("read_evidence",{"reference":proofs[3][0],"start_line":2,"end_line":2})
            if original.get("passage",{}).get("bytes")!=b64encode(proofs[3][2]).decode():raise Failed("Cold matrix original bytes changed.")
            corrected=send("add_evidence",{"caption":"Paid viewer.md","bytes":b64encode(b"Viewer source corrected.").decode(),"replaces":proofs[3][0]})
            if corrected.get("state")!="added":raise Failed("Fixed matrix correction setup failed.")
            fresh=send("read_other_saved_cases",query)
            if fresh.get("rows",[])[3].get("state")!="needs_review" or "pins" in fresh["rows"][3]:
                raise Failed("Fixed matrix returned a stale approved source.")
        after=snapshot(workspace)
        if set(after)!=set(protected) or any(after[name]!=value for name,value in protected.items() if name!="evidence-v1.sqlite3"):
            raise Failed("Fixed matrix correction changed baseline or draft.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            read_only_open(process,window,keyboard)
            def stale_viewer():
                node=table(window);cells=row_cells(node,"Paid viewer")
                if cells is None or exact(cells[0],"Approval needs review") is None:return None
                return cells if exact(cells[1],"Not established from a current approval.") is not None else None
            ui.wait(process,stale_viewer,"Cold matrix did not withhold the exact corrected viewer basis.")
            if ui.button(window,"Read approved source 1 for Paid viewer") is not None:raise Failed("Cold matrix offered stale citation.")
            for label in ("Read approved source 1 for New guest invitation","Read approved source 1 for Paid editor"):
                ui.wait(process,lambda:ui.button(window,label,enabled=True),"Cold matrix lost another independently current source.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Cold matrix quit failed.")
        if snapshot(workspace)!=after:raise Failed("Cold matrix read changed journals.")
    if snapshot(parent_workspace)!=parent_before:raise Failed("Independent fixed matrix changed parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_FIXED_CASE_MATRIX_PASS",flush=True)


def qualify_exact_reader_error_return(api,bus_error,binary,cwd,engine):
    """Installed ordinary reader failures and exact dirty return at a 320px client width."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from contextlib import closing
    import sqlite3
    from test_approval_owner_ipc import owner
    from engine.python.evidence_store import EvidenceStore
    parent_profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent_profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent_profile!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent_profile/".productbrain-draft-smoke").exists()):
        raise Failed("Exact reader errors require the isolated unmarked hosted profile.")
    def journals(workspace):
        return {path.name:path.read_bytes() for path in sorted(workspace.glob("*.sqlite3"))}
    parent_before=journals(parent_workspace)
    with TemporaryDirectory(prefix="pbe-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
             ("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Exact reader profile exceeds private socket path.")
        env={**os.environ,**xdg}
        condition="Guest invited before the change."
        first=b"Original exact guest conditions.\r\n"
        second=b"Corrected exact guest conditions.\r\n"
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Exact reader profile inherited another draft.")
            case={"id":initial["body"]["active_case"],"name":"Earlier invitation","condition":condition,"outcome":"Keep access."}
            result=send("save_draft",{"revision":0,"body":{"title":"Exact citation review","active_case":case["id"],"cases":[case]}})
            if result.get("state")!="saved":raise Failed("Could not retain the real disposable caller.")
            saved=send("read_draft",None)["record"]
            if saved["receipt"]!=result["receipt"] or saved["body"]["cases"]!=[case]:
                raise Failed("Exact saved caller was not read back.")
            def add(raw,prior=None):
                result=send("add_evidence",{"caption":"Exact guest rules.md","bytes":b64encode(raw).decode(),"replaces":prior})
                if result.get("state")!="added":raise Failed("Could not retain exact source revision.")
                return result["reference"]
            original=add(first);corrected=add(second,original)
            if original==corrected:raise Failed("Distinct source revisions collapsed.")
        evidence=workspace/"evidence-v1.sqlite3"
        foreign_product=uuid4().hex
        if foreign_product==saved["product"]:raise Failed("Foreign scope collided with the caller.")
        # Negative control only: seed another valid product in the disposed
        # test database and corrupt one known local revision while the owner
        # is closed. Never alter the parent workspace or any customer bytes.
        with closing(sqlite3.connect(evidence,isolation_level=None)) as fault:
            foreign=EvidenceStore(fault).ingest(foreign_product,"Exact guest rules.md",b"Foreign exact words.\r\n",None)
            changed=fault.execute("UPDATE evidence_revisions SET raw=? WHERE product=? AND revision=? AND raw=?",
                                  (b"Deliberately damaged.",saved["product"],original.removesuffix("#text"),first))
            if changed.rowcount!=1:raise Failed("Exact disposable damaged revision target missing.")
            if EvidenceStore(fault).passage(foreign_product,foreign)["raw"]!=b"Foreign exact words.\r\n":
                raise Failed("Foreign rejection is not a valid different-scope source.")
        missing=uuid4().hex+"#text"
        if len({original,corrected,foreign,missing})!=4:raise Failed("Exact source identities collided.")
        with owner(workspace,runtime) as send:
            def exact_read(reference):
                return send("read_evidence",{"reference":reference,"start_line":None,"end_line":None})
            if (exact_read(corrected).get("passage",{}).get("bytes")!=b64encode(second).decode()
                    or exact_read(original)!={"state":"damaged"} or exact_read(missing)!={"state":"missing"}
                    or exact_read(foreign)!={"state":"missing"}):
                raise Failed("Exact cold owner refused a valid source or admitted a missing, damaged or foreign source.")
        protected=journals(workspace)
        ui=Desktop(api,bus_error)
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            def document():return ui.document(window)
            def region():
                doc=document()
                hits=[n for n in ui.nodes(doc) if ui.label(n)=="Evidence inspector" and ui.has(n,api.STATE_VISIBLE)] if doc else []
                return hits[0] if len(hits)==1 else None
            def text(node):
                try:return " ".join(ui.value(node).split())
                except Unsupported:return ui.label(node)
            def exact_under(node,expected):
                if node is None:return None
                for entry in ui.nodes(node):
                    if not ui.has(entry,api.STATE_VISIBLE):continue
                    if text(entry)==expected or ui.label(entry)==expected:return entry
                    if entry.getChildCount()>0 and " ".join(" ".join(text(leaf) for leaf in ui.nodes(entry)
                            if leaf!=entry and leaf.getChildCount()==0 and ui.has(leaf,api.STATE_VISIBLE)).split())==expected:return entry
                return None
            def showing_focus(label):
                node=ui.button(window,label,enabled=True)
                if node is not None:
                    node.clearCache()
                    if all(ui.has(node,flag) for flag in (api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED)):return node
                return None
            def geometry(width):
                keyboard.check()
                actual=dict(line.split("=",1) for line in x11("getwindowgeometry","--shell",keyboard.id).splitlines() if "=" in line)
                return actual.get("WINDOW")==keyboard.id and actual.get("WIDTH")==str(width)
            def exact_reader_geometry(width):
                area=region()
                if area is None or not geometry(width):return None
                try:_,_,w,h=tuple(area.queryComponent().getExtents(api.DESKTOP_COORDS))
                except (NotImplementedError,AttributeError,RuntimeError,bus_error):return None
                return area if 0<w<=width and h>0 else None
            previous=condition
            for width in (1200,320):
                keyboard.check();x11("windowsize",keyboard.id,str(width),"800")
                ui.wait(process,lambda:proof_or_pending(geometry(width)),"Installed reader client did not reach exact requested width.")
                dirty="Unsaved caller at "+str(width)+" pixels."
                print(f"Native exact reader: strict named caller at {width}px.",flush=True)
                ui.owner_field_edit(process,window,keyboard,"When",dirty,expected=previous,authorized_values={"When":dirty})
                previous=dirty
                ui.activate(process,window,keyboard,"Inspect evidence")
                for reference,expected,explicit in ((missing,"This exact revision is unavailable in this workspace. No other version was opened.",False),
                      (original,"The source bytes couldn’t be verified. No quote was substituted.",True),
                      (foreign,"This exact revision is unavailable in this workspace. No other version was opened.",False)):
                    opener="Open a citation or attach a file"
                    ui.activate(process,window,keyboard,opener)
                    ui.wait(process,lambda:exact_reader_geometry(width),"Native reader exceeds exact client width or is absent.")
                    ui.owner_field_edit(process,window,keyboard,"Citation",corrected,authorized_values={"Citation":corrected})
                    ui.activate(process,window,keyboard,"Open citation")
                    ui.wait(process,lambda:exact_under(region(),second.decode().strip()),"Exact current source did not open.")
                    ui.owner_field_edit(process,window,keyboard,"Citation",reference,expected=corrected,authorized_values={"Citation":reference})
                    ui.activate(process,window,keyboard,"Open citation")
                    ui.wait(process,lambda:exact_under(region(),expected),"Native exact reader did not show the specific failure.")
                    area=region()
                    if (area is None or exact_under(area,second.decode().strip()) is not None or exact_under(area,first.decode().strip()) is not None
                            or exact_under(area,"Foreign exact words.") is not None or exact_under(area,"Exact cited bytes opened.") is not None
                            or any(ui.label(node)=="Cited source text" and ui.has(node,api.STATE_VISIBLE) for node in ui.nodes(area))):
                        raise Failed("Native failed exact read retained or substituted a source.")
                    if explicit:ui.activate(process,window,keyboard,"Return to evidence list")
                    else:keyboard.key("Escape")
                    ui.wait(process,lambda:showing_focus(opener),"Closing native reader did not restore its exact showing opener.")
                ui.activate(process,window,keyboard,"Return to draft")
                def restored():
                    node=ui.owner_named_field(window,"When")
                    if node is not None:
                        node.clearCache()
                        if all(ui.has(node,flag) for flag in (api.STATE_FOCUSED,api.STATE_SHOWING,api.STATE_VISIBLE)) and ui.value(node)==dirty:return node
                    return None
                ui.wait(process,restored,"Native compact or wide reader lost exact unsaved caller or keyboard focus.")
                print(f"Native exact reader: exact named dirty caller returned at {width}px.",flush=True)
                ui.wait(process,lambda:ui.has_status(window,"Unsaved changes"),"Native reader return saved the draft.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Native exact reader did not quit normally.")
        if journals(workspace)!=protected:raise Failed("Native read or close changed durable source, draft, or approval bytes.")
        with owner(workspace,runtime) as send:
            if send("read_draft",None)["record"]!=saved:raise Failed("Cold caller was changed by a reader visit.")
            if send("read_evidence",{"reference":corrected,"start_line":None,"end_line":None}).get("passage",{}).get("bytes")!=b64encode(second).decode():
                raise Failed("Cold current source bytes changed.")
        if journals(workspace)!=protected:raise Failed("Cold exact reader verification changed journals.")
    if journals(parent_workspace)!=parent_before:raise Failed("Independent exact reader witness changed parent journals.")
    print("Native exact reader at 1200/320px installed client width; physical phone/keyboard not qualified.",flush=True)
    print("PRODUCTBRAIN_ORDINARY_EXACT_READER_ERROR_RETURN_PASS",flush=True)


def qualify_scoped_temporal_history(api,bus_error,binary,cwd,engine):
    """Independent real owner records: scoped supersession and unknown vs open."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from test_approval_owner_ipc import owner
    parent=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=parent/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent/".productbrain-draft-smoke").exists()):
        raise Failed("Scoped history requires the exact disposable unmarked owner profile.")
    def snapshot(workspace):
        files=tuple(sorted(workspace.glob("*.sqlite3")))
        if any(path.is_symlink() or not path.is_file() for path in files):
            raise Failed("Scoped history journal inventory is not private regular files.")
        return {path.name:path.read_bytes() for path in files}
    parent_before=snapshot(parent_workspace)
    if not {"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}<=set(parent_before):
        raise Failed("Parent approval journals unavailable.")
    with TemporaryDirectory(prefix="pbt-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),
             ("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Scoped history profile socket path exceeds limit.")
        env={**os.environ,**xdg}
        effective="2020-01-01T00:00:00Z"
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0 or (workspace/"local-approvals-v1.sqlite3").exists():
                raise Failed("Scoped history inherited approval authority.")
            cases=[{"id":initial["body"]["active_case"],"name":"New guest","condition":"Guest invitation",
                    "outcome":"Guest can comment without a paid seat"},
                   {"id":uuid4().hex,"name":"Paid editor","condition":"Existing paid editor","outcome":"Editor keeps editing"},
                   {"id":uuid4().hex,"name":"Earlier invitation","condition":"Earlier guest invitation","outcome":"Earlier guest keeps reading"}]
            body={"title":"Scoped invitation rules","active_case":cases[0]["id"],"cases":cases}
            initial_saved=send("save_draft",{"revision":0,"body":body})
            if initial_saved.get("state")!="saved":raise Failed("Scoped history draft not saved.")
            def record(draft,row,end):
                source=send("add_evidence",{"caption":row["name"]+".md",
                            "bytes":b64encode((row["outcome"]+"\r\n").encode("ascii")).decode("ascii"),"replaces":None})
                if source.get("state")!="added":raise Failed("Exact scoped rule evidence was not retained.")
                request={"product":draft["product"],"case_id":row["id"],"draft":draft["draft"],"draft_revision":draft["revision"],
                         "draft_receipt":draft["receipt"],"locators":[{"reference":source["reference"],"start_line":1,"end_line":1}],
                         "metadata":{"conditions":[{"condition":row["condition"]}],"outcome":row["outcome"],
                         "protections":{"state":"recorded","items":["Existing paid editor retains editing"]},"exclusions":{"state":"none","items":[]},
                         "questions":{"state":"unknown","items":[]},"effective_from":effective,"effective_end":{"state":end}}}
                review=send("prepare_baseline",request)
                if review.get("state")!="review_required":raise Failed("Scoped approval was not independently reviewed.")
                approval=send("approve_baseline",{**request,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":review["review_digest"]})
                if approval.get("state")!="recorded":raise Failed("Scoped approval receipt unavailable.")
                return (source["reference"],approval)
            prior=[record(initial_saved,row,"unknown" if index==2 else "open") for index,row in enumerate(cases)]
            earlier=prior[2][1]["recorded_at"]
            revised={**cases[0],"outcome":"Guest can comment and react without a paid seat"}
            current=send("save_draft",{"revision":initial_saved["revision"],"body":{**body,"cases":[revised,*cases[1:]]}})
            if current.get("state")!="saved":raise Failed("Guest-only draft amendment failed.")
            latest=record(current,revised,"open")
            later=latest[1]["recorded_at"]
            if latest[1]["version"]!=2 or later<=earlier:raise Failed("Distinct recorded guest successor required.")
            # Full exact authority and archived records are evaluated before/after the cold UI session.
            def authority(send):
                checks=[]
                for index,row in enumerate(cases):
                    scope={"product":current["product"],"case_id":row["id"]}
                    for date in (earlier,later):
                        select=latest if index==0 and date==later else prior[index]
                        expected=revised["outcome"] if index==0 and date==later else row["outcome"]
                        view=send("read_baseline_history",{**scope,"recorded_at":date,"effective_at":effective})
                        recorded=send("read_historical_decision",{**scope,"receipt":select[1]["receipt"]})
                        if (view.get("historical_applicability")!=("unknown" if index==2 else "recorded_interval")
                                or len(view.get("versions",[]))!=1 or view["versions"][0]["receipt"]!=select[1]["receipt"]
                                or recorded.get("outcome")!=expected or recorded.get("citations",[{}])[0].get("reference")!=select[0]
                                or recorded.get("protections")!={"state":"recorded","items":["Existing paid editor retains editing"]}):
                            raise Failed("Historical scope, exact source, or applicability changed.")
                        checks.append((view,recorded))
                    active=send("read_baseline",{**scope,"recorded_at":later,"effective_at":effective})
                    if active.get("state")!=("unknown_applicability" if index==2 else "accepted"):
                        raise Failed("Open versus unknown current authority was conflated.")
                    if index!=2 and active.get("receipt")!=(latest if index==0 else prior[index])[1]["receipt"]:
                        raise Failed("Guest supersession changed sibling authority.")
                    if index and send("read_historical_decision",{**scope,"receipt":latest[1]["receipt"]})!={"state":"unavailable"}:
                        raise Failed("Historical receipt escaped exact cohort scope.")
                    checks.append(active)
                return checks
            before_authority=authority(send)
        protected=snapshot(workspace)
        ui=Desktop(api,bus_error)
        all_receipts={record[1]["receipt"] for record in [*prior,latest]}
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            def select_case(index):
                ui.activate(process,window,keyboard,"Review saved case")
                def combo():
                    doc=ui.document(window)
                    nodes=[n for n in ui.nodes(doc) if n.getRoleName() in {"combo box","popup button"} and ui.label(n)=="Saved case"
                           and all(ui.has(n,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if doc else []
                    return nodes[0] if len(nodes)==1 else None
                ui.tab_to(process,window,keyboard,combo,"Saved case",required=True)
                for _ in range(index+1):keyboard.key("Down")
                keyboard.key("Tab")
                reference=latest[0] if index==0 else prior[index][0]
                ui.fill(process,window,keyboard,"Exact citation",reference,authorized_values={"Exact citation":reference})
                ui.activate(process,window,keyboard,"Read case and citation")
                ui.activate(process,window,keyboard,"Approval history")
                ui.activate(process,window,keyboard,"Select historical cutoffs")
            def fill_cutoff(label,value):
                ui.tab_to(process,window,keyboard,lambda:ui.field(window,label),label,required=True)
                keyboard.key("ctrl+a");keyboard.key("BackSpace")
                ui.fill(process,window,keyboard,label,value,authorized_values={label:value})
                field=ui.wait(process,lambda:ui.field(window,label),"Exact cutoff input unavailable.")
                if ui.value(field)!=value:raise Failed("Exact historical cutoff input changed.")
            def exact_scope(receipt,outcome,status):
                doc=ui.document(window)
                regions=[n for n in ui.nodes(doc) if ui.label(n)=="Historical cutoffs"
                         and n.getRoleName() in {"landmark","panel","section","region"} and ui.has(n,api.STATE_VISIBLE)] if doc else []
                if len(regions)!=1:return None
                words=set()
                for node in ui.nodes(regions[0]):
                    node.clearCache()
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    words.add(ui.label(node).strip())
                    try:words.add(ui.value(node).strip())
                    except Unsupported:pass
                return regions[0] if {receipt,outcome,status,"Existing paid editor retains editing"}<=words and not ((all_receipts-{receipt})&words) else None
            for index,row in enumerate(cases):
                select_case(index)
                status="Applicability at this cutoff is unknown." if index==2 else "Recorded interval includes the effective cutoff."
                for date in (earlier,later):
                    selected=latest if index==0 and date==later else prior[index]
                    expected=revised["outcome"] if index==0 and date==later else row["outcome"]
                    fill_cutoff("Recorded cutoff (UTC)",date);fill_cutoff("Effective cutoff (UTC)",effective)
                    ui.activate(process,window,keyboard,"Read historical cutoff")
                    ui.wait(process,lambda:exact_scope(selected[1]["receipt"],expected,status),
                            "Native historical scope omitted exact receipt, intended outcome or applicability.")
                ui.activate(process,window,keyboard,"Return to approval history")
                ui.activate(process,window,keyboard,"Close approval history")
                ui.activate(process,window,keyboard,"Return to draft")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Normal Quit failed after scoped historical inspection.")
        with owner(workspace,runtime) as send:
            if authority(send)!=before_authority:raise Failed("Cold scoped history differed after installed UI reads.")
        if snapshot(workspace)!=protected:raise Failed("Historical scoped inspection mutated an owner journal.")
    if snapshot(parent_workspace)!=parent_before:raise Failed("Scoped history touched parent journals.")
    print("PRODUCTBRAIN_ORDINARY_SCOPED_TEMPORAL_HISTORY_PASS",flush=True)


def qualify_serializer_recovery(api,bus_error,binary,cwd,engine):
    """Ordinary exact contract whose actual CSV exceeds its supported byte budget."""
    from tempfile import TemporaryDirectory
    from uuid import uuid4
    from base64 import b64encode
    from hashlib import sha256
    from test_approval_owner_ipc import owner
    from engine.python.approval_owner import ApprovalOwner
    from engine.python.local_artifact_document import LocalArtifactDocument
    import json,stat
    profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (profile/".productbrain-draft-smoke").exists()):
        raise Failed("Serializer recovery requires exact unmarked disposable hosted profile.")
    def snapshot(root):
        return {p.name:p.read_bytes() for p in sorted(root.glob("*.sqlite3"))}
    parent_before=snapshot(parent)
    with TemporaryDirectory(prefix="pbs-",dir=cwd.resolve().parent) as temp:
        root=Path(temp).resolve(strict=True)
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
            ("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Serializer witness socket path too long.")
        home=Path(xdg["HOME"]);destination=home/"Owner-review-files";destination.mkdir(mode=0o700)
        env={**os.environ,**xdg}
        protections=[f"Protection {i+1}: "+("A restricted customer outcome must remain unchanged after this release. "*10) for i in range(8)]
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Expected new serializer witness profile.")
            case=initial["body"]["active_case"]
            row={"id":case,"name":"Guest comment","condition":"Next guest invitation","outcome":"Guest can comment without increasing paid seats."}
            saved=send("save_draft",{"revision":0,"body":{"title":"Reviewed guest requirements","cases":[row],"active_case":case}})
            if saved.get("state")!="saved":raise Failed("Serializer witness draft was not saved.")
            ref=send("add_evidence",{"caption":"Invitation context.md","bytes":b64encode(b"Customer invitation context.\r\n").decode("ascii"),"replaces":None})["reference"]
            citation={"reference":ref,"start_line":None,"end_line":None}
            scope={"product":saved["product"],"case_id":case}
            request={**scope,"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],"locators":[citation],
                "metadata":{"conditions":[{"condition":row["condition"]}],"outcome":row["outcome"],"protections":{"state":"recorded","items":protections},
                "exclusions":{"state":"recorded","items":["Older guest invitations."]},"questions":{"state":"recorded","items":["Earlier eligibility unresolved."]},
                "effective_from":"2020-01-01T00:00:00Z","effective_end":{"state":"open"}}}
            prepared=send("prepare_baseline",request)
            if prepared.get("state")!="review_required":raise Failed("Long exact accepted protections did not enter review.")
            approved=send("approve_baseline",{**request,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":prepared["review_digest"]})
            if approved.get("state")!="recorded":raise Failed("Long exact accepted protections not recorded.")
            target={**scope,"baseline_receipt":approved["receipt"],"expected_comment":True,"expected_seats":10}
            check=send("prepare_build_checks",target)
            checked=send("approve_build_checks",{**target,"choice":"approve_checks","attempt":uuid4().hex,"review_digest":check["review_digest"]})
            if checked.get("state")!="reviewed_checks":raise Failed("Serializer witness typed check not reviewed.")
            export={**scope,"kind":"reviewed_check_contract","draft":saved["draft"],"revision":saved["revision"],"receipt":saved["receipt"],
                "baseline_receipt":approved["receipt"],"baseline_version":approved["version"],"citation":citation,"check_receipt":checked["check_receipt"]}
            unavailable=send("prepare_local_artifact_document",{**export,"format":"qa-csv","audience":"qa"})
            if unavailable!={"state":"serializer_unavailable","format":"qa-csv","reason":"file_budget"}:
                raise Failed("Actual CSV budget failure absent in installed owner.")
            if send("prepare_local_artifact_document",{**export,"receipt":"f"*32,"format":"qa-csv","audience":"qa"})!={"state":"unavailable"}:
                raise Failed("Wrong authority exposed serializer failure metadata.")
        before=snapshot(workspace);ui=Desktop(api,bus_error,recheck_replaced_reads=True)
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            def select(label):
                document=ui.document(window)
                candidates=[node for node in ui.nodes(document) if node.getRoleName() in {"combo box","popup button"}
                    and ui.label(node)==label and all(ui.has(node,state) for state in
                    (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE))] if document else []
                return candidates[0] if len(candidates)==1 else None
            def choose(label,key,count=1):
                ui.tab_to(process,window,keyboard,lambda:select(label),label,required=True)
                for _ in range(count):keyboard.key(key)
                keyboard.key("Tab")
            print("Native serializer stage: select-saved-case",flush=True)
            ui.activate(process,window,keyboard,"Review saved case")
            choose("Saved case","Down")
            ui.fill(process,window,keyboard,"Exact citation",ref,authorized_values={"Exact citation":ref},required=True)
            print("Native serializer stage: approved-packet",flush=True)
            ui.activate(process,window,keyboard,"Read case and citation")
            ui.activate(process,window,keyboard,"Compare with approved baseline")
            ui.activate(process,window,keyboard,"Preview approved implementation packet")
            ui.activate(process,window,keyboard,"Save build checks to a file")
            print("Native serializer stage: csv-prepare",flush=True)
            choose("Contract format","Down",2)
            ui.activate(process,window,keyboard,"Prepare checked contract")
            ui.wait(process,lambda:ui.has_status(window,"QA · CSV exceeds the file size limit for these reviewed checks. Choose another available format."),
                "Ordinary actual CSV limit did not expose scoped recovery.")
            def failed_control():
                node=ui.button(window,"Prepare checked contract")
                if node is None:return None
                node.clearCache()
                return node if not ui.has(node,api.STATE_SENSITIVE) else None
            ui.wait(process,failed_control,"Failed selected serializer remained enabled.")
            keyboard.check()
            print("Native serializer stage: csv-refusal",flush=True)
            ui.wait(process,lambda:ui.serializer_refusal(window,"QA · CSV exceeds the file size limit for these reviewed checks. Choose another available format."),
                "Exact complete failed CSV refusal unavailable.")
            if list(destination.iterdir()):
                raise Failed("Failed CSV exposed an output or created private bytes.")
            info=workspace.stat()
            independent=LocalArtifactDocument(ApprovalOwner(workspace,workspace_identity=f"{info.st_dev:x}:{info.st_ino:x}",session="f"*32))
            for fmt,audience,display,filename,key in (
                ("engineering-markdown","engineering","Markdown","ProductBrain-checks.md","Home"),
                ("coding-agent-json","coding-agent","JSON","ProductBrain-checks.json","Down")):
                print("Native serializer stage: alternate-prepare",flush=True)
                choose("Contract format",key)
                ui.activate(process,window,keyboard,"Prepare checked contract")
                exact=independent.prepare({**export,"format":fmt,"audience":audience})
                if (exact.get("state")!="document_preview" or exact["display"]["decision"]["receipt"]!=approved["receipt"]
                        or exact["display"]["typedReview"]["receipt"]!=checked["check_receipt"]):
                    raise Failed("Alternative exact installed serializer could not be reconstructed.")
                print("Native serializer stage: alternate-save",flush=True)
                select_native_artifact_folder(ui,process,window,keyboard,destination,display,trigger="Save reviewed contract…",selected_home=home)
                ui.wait(process,lambda:ui.has_status(window,f"Saved {filename} privately. Nothing was executed or sent."),
                    "Another supported format did not recover.")
                path=destination/filename
                mode=path.lstat()
                if stat.S_IMODE(mode.st_mode)!=0o600 or mode.st_nlink!=1 or sha256(path.read_bytes()).hexdigest()!=exact["digest"]:
                    raise Failed("Recovered format bytes differed from exact reviewed scope.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Serializer recovery did not quit normally.")
        if {p.name for p in destination.iterdir()}!={"ProductBrain-checks.md","ProductBrain-checks.json"}:
            raise Failed("Failed CSV produced an unexpected output.")
        markdown=json.loads(subprocess.run(["pandoc","-f","gfm","-t","json",str(destination/"ProductBrain-checks.md")],capture_output=True,check=True,timeout=15).stdout)
        blocks=[block for block in markdown["blocks"] if block["t"]=="CodeBlock"]
        if len(blocks)!=1:raise Failed("Recovered Engineering format did not parse.")
        md=json.loads(blocks[0]["c"][1]);agent=json.loads((destination/"ProductBrain-checks.json").read_bytes())
        if any(md[key]!=agent[key] for key in ("scope","decision","typedReview","source","accepted","checks","scopeDigest","checksDigest")):
            raise Failed("Recovered serializers changed the exact common scope.")
        seats=next(row for row in agent["checks"] if row["id"]=="paid-seats")
        if (seats["expected"]!={"unit":"seats","operator":"eq","value":10} or seats["forbidden"]!={"unit":"seats","operator":"ne","value":10}
                or agent["accepted"]["protections"]["items"]!=protections):
            raise Failed("Recovered serializers lost a protected check or exact owner clause.")
        if snapshot(workspace)!=before or snapshot(parent)!=parent_before:
            raise Failed("Serializer recovery changed approved authority or parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_SERIALIZER_RECOVERY_PASS",flush=True)


def qualify_project_skill_setup(api,bus_error,binary,cwd,codex_executable):
    """Native local project selection, reviewed install/remove and real host discovery."""
    from tempfile import TemporaryDirectory
    from hashlib import sha256
    from engine.python.skill_install import ASSETS,BUNDLE,RECEIPT
    from probe_codex_skill_discovery import probe
    import stat
    import json
    profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    workspace=profile/"org.productbrain.desktop"/"workspace-v1"
    home=Path(os.environ["HOME"]).resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd.resolve()/"data" or home!=cwd.resolve()/"home"
            or (profile/".productbrain-draft-smoke").exists() or not codex_executable.is_file()):
        raise Failed("Skill setup requires the exact disposable unmarked hosted profile and pinned real host.")
    def snapshot():
        result={}
        for path in sorted(workspace.rglob("*")):
            info=path.lstat()
            if path.is_symlink() or info.st_uid!=os.geteuid() or path.name.startswith(".productbrain.owner"):
                raise Failed("Unexpected live or linked owner workspace entry.")
            relative=str(path.relative_to(workspace))
            if stat.S_ISDIR(info.st_mode):result[relative]=("directory",stat.S_IMODE(info.st_mode))
            elif stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=64*1024*1024:
                result[relative]=("file",stat.S_IMODE(info.st_mode),path.read_bytes())
            else:raise Failed("Unexpected private workspace inventory.")
        if not {"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}<=set(result):
            raise Failed("Native skill witness lacks actual parent workspace journals.")
        return result
    before=snapshot()
    ui=Desktop(api,bus_error)
    with TemporaryDirectory(prefix="Owner-codex-project-",dir=home) as selected, TemporaryDirectory(prefix="pbc-",dir=cwd.resolve().parent) as cold:
        project=Path(selected).resolve(strict=True);isolated=Path(cold).resolve(strict=True)
        host_env={"PATH":os.defpath,"HOME":str(isolated),"CODEX_HOME":str(isolated)}
        other=isolated/"other-project/.agents/skills/productbrain"
        other.mkdir(parents=True,mode=0o700)
        (other/"SKILL.md").write_bytes(b"Unrelated same-name skill.")
        subprocess.run(["git","init","-q",str(project)],env=host_env,check=True,timeout=8)
        skills=project/".agents/skills";legacy=skills/"productbrain-graph"
        # Only the leaf receives the supplied mode with parents=True.
        # Every disposable host-directory component must be owner-controlled,
        # independent of the ambient runner umask.
        for directory in (skills.parent,skills,legacy):directory.mkdir(mode=0o700)
        graph=b"---\nname: productbrain-graph\ndescription: Use for legacy graph-only requests.\n---\n"
        (legacy/"SKILL.md").write_bytes(graph)
        unrelated=project/".agents/settings.json";settings=b'{"unrelated":true}';unrelated.write_bytes(settings)
        if set(probe(str(codex_executable),host_env,project))!={"productbrain-graph"}:
            raise Failed("Real host did not establish the legacy-only initial project.")
        def pick(process,window,keyboard):
            title="Choose Codex project folder"
            def dialog():
                apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
                nodes=[node for app in apps for node in ui.nodes(app) if node.getRoleName() in {"file chooser","dialog","frame"}
                       and ui.label(node)==title and ui.has(node,api.STATE_VISIBLE)]
                return nodes[0] if len(nodes)==1 else None
            def picker_instance():
                try:
                    active=x11("getactivewindow")
                    if (not re.fullmatch(r"[1-9][0-9]*",active) or x11("getwindowpid",active)!=str(process.pid)
                            or x11("getwindowname",active)!=title or dialog() is None):return None
                    return DiscoveryPicker(process,active,project,title=title)
                except Unsupported:return None
            ui.activate(process,window,keyboard,"Choose Codex project folder")
            picker=ui.wait(process,picker_instance,"Exact owned Codex project picker unavailable.",unsupported=True)
            if picker.root.parent!=home or picker.directory_identity(home)!=picker.parent_identity:raise Failed("Project home identity changed.")
            picker.key("alt+Home")
            def row(selected=False):
                picker.check();return gtk_discovery_folder_row(ui,dialog(),home.name,project.name,selected=selected)
            def guard():
                return row() is not None and picker.directory_identity(home)==picker.parent_identity and picker.directory_identity()==picker.root_identity
            def bounds(node):return tuple(node.queryComponent().getExtents(api.DESKTOP_COORDS))
            ui.wait(process,row,"Exact selected disposable Codex folder unavailable.",unsupported=True)
            picker.click_verified(row,guard,bounds)
            ui.wait(process,lambda:row(True),"Exact project folder was not selected.")
            def accept():
                picker.check();return gtk_discovery_accept_button(ui,dialog(),label="Preview skill setup")
            ui.wait(process,accept,"Exact project preview action unavailable.",unsupported=True)
            picker.click_verified(accept,lambda:guard() and row(True) is not None,bounds)
            ui.wait(process,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,"Project chooser did not return to app.")
            keyboard.check()
        def start(process,window,keyboard,heading):
            ui.activate(process,window,keyboard,"Settings")
            ui.activate(process,window,keyboard,"Set up Codex project skill")
            pick(process,window,keyboard)
            def exact_heading(name):
                document=ui.document(window)
                return ui.find(document,name,{"heading"}) if document else None
            ui.wait(process,lambda:exact_heading(heading),"Owner project review unavailable.")
            ui.wait(process,lambda:ui.has_status(window,"Existing graph skill detected. It stays unchanged and retains its own triggers.")
                    or exact_text(window,"Existing graph skill detected. It stays unchanged and retains its own triggers."),
                    "Existing legacy graph was not identified in project review.")
            ui.activate(process,window,keyboard,"Review exact file differences")
            for name in (*ASSETS,RECEIPT):
                relative=".agents/skills/productbrain/"+name
                ui.wait(process,lambda:exact_heading(relative),"Exact fixed skill file diff was missing.")
        def exact_text(window,expected):
            document=ui.document(window)
            for node in ui.nodes(document) if document else ():
                if not ui.has(node,api.STATE_VISIBLE):continue
                if ui.label(node)==expected:return node
                try:
                    if ui.value(node).strip()==expected:return node
                except Unsupported:pass
            return None
        target=skills/"productbrain"
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process);start(process,window,keyboard,"Review skill installation")
            ui.activate(process,window,keyboard,"Install project skill")
            ui.wait(process,lambda:ui.has_status(window,"ProductBrain skill installed in this project. No host settings or data access changed."),
                    "Actual local project skill was not installed.")
            receipt=json.loads((target/RECEIPT).read_bytes())
            hashes={name:sha256((BUNDLE/name).read_bytes()).hexdigest() for name in ASSETS}
            if receipt!={"version":"1","host":"codex","project":str(project),"files":hashes} or any((target/name).read_bytes()!=(BUNDLE/name).read_bytes() for name in ASSETS):
                raise Failed("Actual project skill bytes or version receipt differed from exact bundle.")
            discovered=probe(str(codex_executable),host_env,project)
            if (set(discovered)!={"productbrain","productbrain-graph"} or discovered["productbrain"].get("enabled") is not True
                    or discovered["productbrain"].get("path")!=str(target/"SKILL.md") or "CSS-only" not in discovered["productbrain"].get("description","")):
                raise Failed("Real offline Codex discovery did not preserve separate skill names and exact path.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after local skill installation failed.")
        if snapshot()!=before:raise Failed("Local skill install changed the ordinary owner workspace.")
        receipt_bytes=(target/RECEIPT).read_bytes()
        with launched(binary,cwd) as process:
            window,keyboard=enter(ui,process);start(process,window,keyboard,"Review skill removal")
            if (target/RECEIPT).read_bytes()!=receipt_bytes:raise Failed("Cold project inspection changed its installed receipt.")
            ui.activate(process,window,keyboard,"Remove unchanged project skill")
            ui.wait(process,lambda:ui.has_status(window,"ProductBrain skill removed. Other project skills and settings are unchanged."),
                    "Exact reviewed local project skill did not uninstall.")
            if target.exists() or set(probe(str(codex_executable),host_env,project))!={"productbrain-graph"}:
                raise Failed("Real offline Codex did not return to legacy-only discovery.")
            if ((legacy/"SKILL.md").read_bytes()!=graph or unrelated.read_bytes()!=settings
                    or (other/"SKILL.md").read_bytes()!=b"Unrelated same-name skill."):
                raise Failed("Unrelated or legacy project files changed.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Cold project removal quit failed.")
        if snapshot()!=before:raise Failed("Skill removal modified ordinary owner data.")
    print("PRODUCTBRAIN_ORDINARY_PROJECT_SKILL_SETUP_PASS",flush=True)


def qualify_local_backup_recovery(api,bus_error,binary,cwd,engine):
    """Native selected sealed backup, actual checked copy and cold authority denial."""
    from tempfile import TemporaryDirectory
    from hashlib import sha256
    from base64 import b64encode,b64decode
    from datetime import datetime,timezone
    from test_approval_owner_ipc import owner
    from engine.python.workspace_ipc import LocalPeerError
    import ctypes,json,stat,shutil
    from uuid import uuid4
    profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    home=Path(os.environ["HOME"]).resolve(strict=True)
    active=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd.resolve()/"data" or home!=cwd.resolve()/"home"
            or home.stat().st_uid!=os.geteuid() or stat.S_IMODE(home.stat().st_mode)!=0o700
            or (profile/".productbrain-draft-smoke").exists() or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))):
        raise Failed("Backup recovery requires exact unmarked disposable hosted profile and installed engine.")
    def snapshot(root):
        result={}
        for path in sorted(root.rglob("*")):
            info=path.lstat()
            if path.is_symlink() or info.st_uid!=os.geteuid() or path.name.startswith(".productbrain.owner"):
                raise Failed("Unexpected live or linked backup witness entry.")
            relative=str(path.relative_to(root))
            if stat.S_ISDIR(info.st_mode):result[relative]=("directory",stat.S_IMODE(info.st_mode))
            elif stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=64*1024*1024:
                result[relative]=("file",stat.S_IMODE(info.st_mode),path.read_bytes())
            else:raise Failed("Unexpected private backup witness inventory.")
        return result
    before=snapshot(active)
    required={"drafts-v1.sqlite3","evidence-v1.sqlite3","local-approvals-v1.sqlite3"}
    if not required<=set(before):raise Failed("Backup witness has no independent parent approval data.")
    ui=Desktop(api,bus_error)
    with TemporaryDirectory(prefix="pbr-",dir=cwd.resolve().parent) as temporary, TemporaryDirectory(prefix="Owner-recovery-parent-",dir=home) as selected:
        base=Path(temporary).resolve(strict=True)
        source=base/"source";source.mkdir(mode=0o700);runtime=base/"run";runtime.mkdir(mode=0o700)
        destination=Path(selected).resolve(strict=True)
        backup=home/("Owner-sealed-backup-"+uuid4().hex[:12])
        # Monitor only this disposable source's kernel OPEN/ACCESS metadata;
        # no payload recording, no account or external connection.
        grant_folder=base/"selected";grant_folder.mkdir(mode=0o700)
        grant_file=grant_folder/"Retained local policy.md"
        grant_raw=b"Known retained local wording.\r\n"
        grant_file.write_bytes(grant_raw);grant_file.chmod(0o600)
        libc=ctypes.CDLL(None,use_errno=True)
        monitor=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
        if monitor<0:raise Failed("Local recovery source-open monitor unavailable.")
        def drain_opens():
            count=0
            while True:
                try:count+=len(os.read(monitor,64*1024))
                except BlockingIOError:return count
        try:
            if libc.inotify_add_watch(monitor,os.fsencode(grant_file),0x20|0x1)<0:
                raise Failed("Cannot monitor exact local recovery source.")
            with owner(source,runtime) as send:
                initial=send("read_draft",None)["record"]
                case={"id":initial["body"]["active_case"],"name":"Recovered guest","condition":"New invitation","outcome":"No extra paid seat"}
                saved=send("save_draft",{"revision":initial["revision"],"body":{**initial["body"],"title":"Archived decision","cases":[case]}})
                if saved["state"]!="saved":raise Failed("Backup source draft did not save.")
                raw=b"Original guest policy.\r\nNo extra paid seat.\r\n"
                ref=send("add_evidence",{"caption":"Policy.md","bytes":b64encode(raw).decode(),"replaces":None})["reference"]
                request={"product":saved["product"],"case_id":case["id"],"draft":saved["draft"],"draft_revision":saved["revision"],"draft_receipt":saved["receipt"],
                         "locators":[{"reference":ref,"start_line":2,"end_line":2}],
                         "metadata":{"conditions":[{"condition":case["condition"]}],"outcome":case["outcome"],
                         "protections":{"state":"recorded","items":["Existing paid editor access"]},"exclusions":{"state":"none","items":[]},
                         "questions":{"state":"unknown","items":[]},"effective_from":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                         "effective_end":{"state":"open"}}}
                approved=send("prepare_baseline",request)
                intent={**request,"choice":"approve_selected","attempt":uuid4().hex,"review_digest":approved["review_digest"]}
                if send("approve_baseline",intent)["state"]!="recorded":raise Failed("Backup source lacks actual historical approval.")
                old_record=send("read_draft",None)["record"]
                # Real ordinary selected-file retention gives no continuing
                # capability; explicitly authorize a separate session grant.
                folder=send("discover_preview",{"path":str(grant_folder)})["selection"]
                staged=send("discover_step",{"selection":folder})["files"][0]["staged"]
                selection={"selection":folder,"staged":staged}
                send("inspect_staged_source",{**selection,"start_line":None,"end_line":None})
                retained=send("retain_staged_source",{**selection,"choice":"keep_as_evidence"})
                if retained["state"]!="retained_evidence":raise Failed("Backup connector source was not retained.")
                connector_ref=retained["reference"]
                eligible=send("read_local_connector",{})
                if eligible["state"]!="eligible":raise Failed("Retained connector source was not eligible.")
                old_key={"selection":eligible["selection"]}
                old_grant={**old_key,"choice":"authorize_one_local_source"}
                active_grant=send("authorize_local_connector",old_grant)
                if active_grant["state"]!="active" or active_grant["health"]!="checked_local":
                    raise Failed("Owner-authorized local grant not active.")
                drain_opens()
                if send("queue_local_connector",old_key)["state"]!="queued" or send("run_local_connector",old_key)["fetch_attempts"]!=1 or drain_opens()==0:
                    raise Failed("Positive owner-authorized read did not actually open the selected file.")
                if send("queue_local_connector",old_key)["state"]!="queued":
                    raise Failed("Expected a second pending old-grant refresh.")
                grant_file.write_bytes(b"Changed after the original grant.\r\n");drain_opens()
                old_owner=json.loads((source/".productbrain.owner.json").read_text())
                old_identity=(old_owner["workspace"],old_owner["incarnation"])
                # A live workspace cannot be a backup source.
                live_backup=base/"live-backup"
                refused=subprocess.run([str(engine),"--workspace-recovery"],input=json.dumps({"choice":"create_backup",
                    "source":str(source),"destination":str(live_backup)})+"\n",text=True,capture_output=True,timeout=30)
                if refused.returncode==0 or live_backup.exists() or drain_opens():
                    raise Failed("Live workspace or queued grant was copied/read.")
            source_before=snapshot(source)
            if any(old_key["selection"].encode() in entry[2] for entry in source_before.values() if entry[0]=="file"):
                raise Failed("Session-only connector selection leaked into cold workspace files.")
            # Explicitly reject rather than silently include an unexpected
            # credential file containing the actual disposable stale handle.
            unexpected=source/"connector-token.json";unexpected.write_text(json.dumps(old_grant));unexpected.chmod(0o600)
            denied=base/"credential-backup"
            try:
                refused=subprocess.run([str(engine),"--workspace-recovery"],input=json.dumps({"choice":"create_backup",
                    "source":str(source),"destination":str(denied)})+"\n",text=True,capture_output=True,timeout=30)
                if refused.returncode==0 or denied.exists() or drain_opens():
                    raise Failed("Unknown credential file was accepted or opened source.")
            finally:unexpected.unlink()
            if snapshot(source)!=source_before:raise Failed("Rejected credential backup altered the source workspace.")
            result=subprocess.run([str(engine),"--workspace-recovery"],input=json.dumps({"choice":"create_backup",
                "source":str(source),"destination":str(backup)})+"\n",text=True,capture_output=True,timeout=30)
            if result.returncode!=0:raise Failed("Installed offline backup creation failed.")
            manifest=json.loads(result.stdout)
            fingerprint=sha256((backup/"recovery-manifest.json").read_bytes()).hexdigest()
            if manifest.get("state")!="backup_created" or manifest.get("manifest_sha256")!=fingerprint:
                raise Failed("Independent installed backup fingerprint differs.")
            backup_before=snapshot(backup)
            if not required<=set(backup_before) or any(old_key["selection"].encode() in entry[2] for entry in backup_before.values() if entry[0]=="file"):
                raise Failed("Sealed backup lacks reviewed data or contains old connector capability.")
            if drain_opens():raise Failed("Sealing backup read the selected external source.")
            def pick(process,window,keyboard,path,title,launcher,action,*,cancel=False):
                def dialog():
                    apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
                    nodes=[node for app in apps for node in ui.nodes(app) if node.getRoleName() in {"file chooser","dialog","frame"}
                           and ui.label(node)==title and ui.has(node,api.STATE_VISIBLE)]
                    return nodes[0] if len(nodes)==1 else None
                def picker_instance():
                    try:
                        active_win=x11("getactivewindow")
                        if (not re.fullmatch(r"[1-9][0-9]*",active_win) or x11("getwindowpid",active_win)!=str(process.pid)
                                or x11("getwindowname",active_win)!=title or dialog() is None):return None
                        return DiscoveryPicker(process,active_win,path,title=title)
                    except Unsupported:return None
                ui.activate(process,window,keyboard,launcher)
                picker=ui.wait(process,picker_instance,"Exact owned backup folder picker unavailable.",unsupported=True)
                if picker.root.parent!=home or picker.directory_identity(home)!=picker.parent_identity:
                    raise Failed("Backup picker home identity changed.")
                picker.key("alt+Home")
                def row(selected=False):
                    picker.check();return gtk_discovery_folder_row(ui,dialog(),home.name,path.name,selected=selected)
                def guard():
                    return row() is not None and picker.directory_identity(home)==picker.parent_identity and picker.directory_identity()==picker.root_identity
                def bounds(node):return tuple(node.queryComponent().getExtents(api.DESKTOP_COORDS))
                ui.wait(process,row,"Exact disposable backup folder row unavailable.",unsupported=True)
                picker.click_verified(row,guard,bounds)
                ui.wait(process,lambda:row(True),"Backup folder not selected.")
                if cancel:
                    picker.key("Escape")
                else:
                    def accept():
                        picker.check();return gtk_discovery_accept_button(ui,dialog(),label=action)
                    ui.wait(process,accept,"Exact backup action unavailable.",unsupported=True)
                    picker.click_verified(accept,lambda:guard() and row(True) is not None,bounds)
                ui.wait(process,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,"Recovery chooser did not return to app.")
                keyboard.check()
            def status(process,window,label):
                ui.wait(process,lambda:ui.has_status(window,label),"Exact backup recovery status unavailable.",seconds=25)
            def focused_heading(window,name):
                doc=ui.document(window)
                node=ui.find(doc,name,{"heading"}) if doc else None
                if node is None:return None
                node.clearCache()
                return node if all(ui.has(node,value) for value in (api.STATE_FOCUSED,api.STATE_VISIBLE,api.STATE_SHOWING)) else None
            with launched(binary,cwd) as process:
                window,keyboard=enter(ui,process)
                ui.activate(process,window,keyboard,"Settings")
                ui.activate(process,window,keyboard,"Check a backup")
                field="Retained manifest fingerprint"
                wrong="0"*64
                ui.owner_field_edit(process,window,keyboard,field,wrong,authorized_values={field:wrong})
                pick(process,window,keyboard,backup,"Choose sealed product backup","Choose sealed backup","Check backup integrity")
                status(process,window,"Backup could not be verified. Check the independently retained fingerprint and sealed folder. Nothing was restored.")
                ui.owner_field_edit(process,window,keyboard,field,fingerprint,expected=wrong,authorized_values={field:fingerprint})
                pick(process,window,keyboard,backup,"Choose sealed product backup","Choose sealed backup","Check backup integrity")
                ui.wait(process,lambda:focused_heading(window,"Backup integrity verified"),"Exact verified backup review did not receive focus.")
                if list(destination.iterdir()):raise Failed("Inspect wrote a recovery destination.")
                pick(process,window,keyboard,destination,"Choose recovery parent folder","Choose recovery destination","Restore new private copy",cancel=True)
                status(process,window,"Recovery cancelled. Inspect the backup again before restoring.")
                if list(destination.iterdir()):raise Failed("Cancelled native recovery created output.")
                pick(process,window,keyboard,backup,"Choose sealed product backup","Choose sealed backup","Check backup integrity")
                ui.wait(process,lambda:focused_heading(window,"Backup integrity verified"),"Backup reinspection unavailable.")
                # The disposable sealed copy changes after its exact review.
                # No production folder, live workspace or credential is touched.
                altered=backup/"evidence-v1.sqlite3"
                if altered.is_symlink() or altered.read_bytes()!=backup_before["evidence-v1.sqlite3"][2]:
                    raise Failed("Disposable backup tamper precondition differs.")
                with altered.open("ab") as file:file.write(b"Deliberate disposable corruption")
                pick(process,window,keyboard,destination,"Choose recovery parent folder","Choose recovery destination","Restore new private copy")
                status(process,window,"Recovery was not confirmed. Check the chosen parent for ProductBrain-recovered before retrying. No existing folder will be overwritten.")
                if list(destination.iterdir()):raise Failed("Changed sealed bytes were published.")
                altered.write_bytes(backup_before["evidence-v1.sqlite3"][2])
                if snapshot(backup)!=backup_before:raise Failed("Disposable backup restoration differed.")
                pick(process,window,keyboard,backup,"Choose sealed product backup","Choose sealed backup","Check backup integrity")
                ui.wait(process,lambda:focused_heading(window,"Backup integrity verified"),"Repaired disposable backup was not freshly reviewed.")
                pick(process,window,keyboard,destination,"Choose recovery parent folder","Choose recovery destination","Restore new private copy")
                status(process,window,"Private recovery copy created in ProductBrain-recovered. Historical approvals are not active. Your current workspace is unchanged.")
                target=destination/"ProductBrain-recovered"
                recovered_before=snapshot(target)
                expected={"drafts-v1.sqlite3","evidence-v1.sqlite3","historical-not-authority","historical-not-authority/local-approvals-v1.sqlite3",
                          "historical-not-authority/discovery-staging-v1.sqlite3"}
                if set(recovered_before)!=expected or recovered_before["historical-not-authority/local-approvals-v1.sqlite3"]!=("file",0o400,backup_before["local-approvals-v1.sqlite3"][2]):
                    raise Failed("Recovered original approval was not exact historical non-authority.")
                staging_name="discovery-staging-v1.sqlite3"
                if (backup_before[staging_name][2]!=source_before[staging_name][2] or
                        recovered_before["historical-not-authority/"+staging_name]!=("file",0o400,source_before[staging_name][2])):
                    raise Failed("Staging history was discarded, modified or restored as active authority.")
                for name in ("drafts-v1.sqlite3","evidence-v1.sqlite3"):
                    if recovered_before[name]!=("file",0o600,backup_before[name][2]):
                        raise Failed("Recovered exact active database differs.")
                pick(process,window,keyboard,backup,"Choose sealed product backup","Choose sealed backup","Check backup integrity")
                ui.wait(process,lambda:focused_heading(window,"Backup integrity verified"),"Repeat backup review unavailable.")
                pick(process,window,keyboard,destination,"Choose recovery parent folder","Choose recovery destination","Restore new private copy")
                status(process,window,"Recovery was not confirmed. Check the chosen parent for ProductBrain-recovered before retrying. No existing folder will be overwritten.")
                if snapshot(target)!=recovered_before:raise Failed("Repeat recovery overwrote original bytes.")
                ui.activate(process,window,keyboard,"Close backup recovery")
                def focused_opener():
                    node=ui.button(window,"Check a backup",enabled=True)
                    if node is None:return None
                    node.clearCache()
                    return node if ui.has(node,api.STATE_FOCUSED) else None
                ui.wait(process,focused_opener,"Backup recovery lost keyboard return.")
                ui.activate(process,window,keyboard,"Quit")
                if process.wait(timeout=9)!=0:raise Failed("Backup witness did not Quit.")
            if snapshot(active)!=before or snapshot(backup)!=backup_before or snapshot(source)!=source_before:
                raise Failed("Native recovery changed a previous workspace or sealed source.")
            # Open the new copy through the genuine packaged owner only; do
            # not switch or migrate the application's current workspace.
            with owner(target,runtime) as send:
                if send("read_draft",None)["record"]!=old_record:raise Failed("Cold recovered draft identity or receipt differs.")
                new_owner=json.loads((target/".productbrain.owner.json").read_text())
                if new_owner["workspace"]==old_identity[0] or new_owner["incarnation"]==old_identity[1]:
                    raise Failed("Recovery reused previous workspace or owner incarnation.")
                connector_before=(target/"evidence-v1.sqlite3").read_bytes()
                status=send("read_local_connector",{})
                if (status["state"]!="unselected" or status["health"]!="not_current" or status["fetch_attempts"]!=0 or "selection" in status):
                    raise Failed("Recovery resurrected old connector state.")
                for operation,payload in (("queue_local_connector",old_key),("run_local_connector",old_key),("authorize_local_connector",old_grant)):
                    if send(operation,payload)!={"state":"unavailable"}:raise Failed("Cold old grant selection was usable: "+operation)
                old_passage=send("read_evidence",{"reference":connector_ref,"start_line":None,"end_line":None})
                if old_passage["state"]!="passage" or b64decode(old_passage["passage"]["bytes"])!=grant_raw:
                    raise Failed("Retained original connector evidence did not survive recovery.")
                if send("read_local_connector",{})!=status or (target/"evidence-v1.sqlite3").read_bytes()!=connector_before or drain_opens():
                    raise Failed("Cold old connector request changed state, opened source or wrote evidence.")
                recovered_source=send("read_evidence",{"reference":ref,"start_line":None,"end_line":None})
                if recovered_source["state"]!="passage" or b64decode(recovered_source["passage"]["bytes"])!=raw:
                    raise Failed("Cold recovered exact evidence bytes or revision differs.")
                if send("approve_baseline",intent)!={"state":"review_again"}:raise Failed("Old approval replay gained active authority.")
                try:send("select_local_backup",{"selection":None,"fingerprint":fingerprint},authenticated=False)
                except (LocalPeerError,ConnectionError):pass
                else:raise Failed("Unauthenticated recipient reached backup operation.")
            if (target/"local-approvals-v1.sqlite3").exists() or (target/"historical-not-authority/local-approvals-v1.sqlite3").read_bytes()!=backup_before["local-approvals-v1.sqlite3"][2]:
                raise Failed("Cold recovery resurrected approval authority or altered historical bytes.")
        finally:
            os.close(monitor)
            if backup.exists():shutil.rmtree(backup)
    print("PRODUCTBRAIN_ORDINARY_BACKUP_RECOVERY_PASS",flush=True)

def qualify_pending_investigation(api,bus_error,binary,cwd,engine):
    """A normal installed unsent packet survives cold launch without re-prepare."""
    import json
    from tempfile import TemporaryDirectory
    from base64 import b64encode
    from contextlib import closing
    import sqlite3
    from test_approval_owner_ipc import owner
    from engine.python.workspace_ipc import LocalPeerError
    profile=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    parent_workspace=profile/"org.productbrain.desktop"/"workspace-v1"
    if (os.environ.get("GITHUB_ACTIONS")!="true" or profile!=cwd.resolve()/"data" or
            engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE","")) or
            (profile/".productbrain-draft-smoke").exists()):
        raise Failed("Pending investigation qualification requires an exact unmarked hosted profile.")
    def journals(workspace):
        paths=tuple(sorted(workspace.glob("*.sqlite3")))
        if any(p.is_symlink() or not p.is_file() for p in paths):
            raise Failed("Expected exact disposable pending investigation journals.")
        return {p.name:p.read_bytes() for p in paths}
    parent_before=journals(parent_workspace)
    with TemporaryDirectory(prefix="pbi-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),
            ("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for path in xdg.values():Path(path).mkdir(mode=0o700)
        workspace=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        workspace.parent.mkdir(mode=0o700);workspace.mkdir(mode=0o700)
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain";runtime.mkdir(mode=0o700)
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:
            raise Failed("Independent pending profile requires a bounded private runtime path.")
        env={**os.environ,**xdg}
        title="Pending guest invitation";condition="Guest invited before change";changed="A new saved condition only"
        with owner(workspace,runtime) as send:
            initial=send("read_draft",None)["record"]
            if initial["revision"]!=0:raise Failed("Independent investigation profile was not fresh.")
            case={"id":initial["body"]["active_case"],"name":title,"condition":condition,"outcome":"Keep access"}
            body={"title":"Guest investigation","active_case":case["id"],"cases":[case]}
            saved=send("save_draft",{"revision":0,"body":body})
            if saved.get("state")!="saved":raise Failed("Independent investigation draft setup failed.")
            initial_scope={"product":saved["product"],"draft":saved["draft"],"revision":saved["revision"],
                           "receipt":saved["receipt"],"case":case["id"]}
            source=send("add_evidence",{"caption":"Not included.md","bytes":b64encode(b"PRIVATE LINKED EVIDENCE.\r\n").decode("ascii"),
                                       "replaces":None})
            if source.get("state")!="added":raise Failed("Investigation source setup failed.")
            query={"scope":"pending-investigations","request":"a"*32,**initial_scope}
            if send("read_overview",query)!={"state":"pending_investigations","request":query["request"],
                    "binding":initial_scope,"partial":False,"rows":[]} or (workspace/"investigation-jobs-v1.sqlite3").exists():
                raise Failed("Reading an empty pending list created or invented work.")
            try:send("read_overview",query,authenticated=False)
            except (LocalPeerError,ConnectionError):pass
            else:raise Failed("Untrusted caller opened a pending investigation list.")
        before=journals(workspace)
        ui=Desktop(api,bus_error)
        pending_label="Pending local investigations"
        def focused_button(label):
            node=ui.button(window,label,enabled=True)
            if node is not None:
                node.clearCache()
                if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
            return None
        def current_markdown():
            ui.activate(process,window,keyboard,"Select Markdown")
            def focused():
                node=ui.field(window,"Investigation Markdown")
                if node is not None:
                    node.clearCache()
                    if ui.has(node,api.STATE_FOCUSED) and ui.has(node,api.STATE_SHOWING):return node
                return None
            return ui.value(ui.wait(process,focused,"Pending local packet Markdown was not focused."))
        def job_rows():
            path=workspace/"investigation-jobs-v1.sqlite3"
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                rows=db.execute("SELECT id,digest,state,fence,expires FROM jobs ORDER BY id").fetchall()
                if db.execute("SELECT count(*) FROM results").fetchone()!=(0,):
                    raise Failed("An unsent manual investigation acquired an unexpected result.")
                return rows
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,"Prepare investigation")
            first=current_markdown()
            if condition not in first or "PRIVATE LINKED EVIDENCE" in first:
                raise Failed("First installed packet did not retain exact saved-only scope.")
            export_folder=Path(xdg["HOME"])/"Local packet copies"
            export_folder.mkdir(mode=0o700)
            saved_file=export_folder/"ProductBrain-investigation.md"
            def export_copy(cancel=False):
                select_native_artifact_folder(ui,process,window,keyboard,export_folder,"Markdown",
                    cancel=cancel,trigger="Export private packet…",selected_home=xdg["HOME"])
            export_copy(cancel=True)
            ui.wait(process,lambda:ui.has_status(window,"Export cancelled. Nothing was sent."),"Local packet cancel was not confirmed.")
            if list(export_folder.iterdir()):raise Failed("Cancelled packet export wrote a file.")
            export_copy()
            ui.wait(process,lambda:ui.has_status(window,"Saved ProductBrain-investigation.md privately. Nothing was sent."),"Ordinary exact packet save was not confirmed.")
            if saved_file.read_bytes()!=first.encode("utf-8") or saved_file.stat().st_mode&0o777!=0o600:
                raise Failed("Saved investigation bytes or permissions changed.")
            export_copy()
            ui.wait(process,lambda:ui.has_status(window,"Copy not confirmed. Choose a private folder without an existing packet. Nothing was sent."),"Packet overwrite refusal unavailable.")
            if saved_file.read_bytes()!=first.encode("utf-8") or list(export_folder.iterdir())!=[saved_file]:
                raise Failed("A repeated export replaced or leaked a private packet.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button("Prepare investigation"),"First pending packet lost its opener.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("First locally prepared packet did not Quit normally.")
        first_bytes=journals(workspace)
        if set(first_bytes)!=(set(before)|{"investigation-jobs-v1.sqlite3"}) or any(first_bytes[k]!=v for k,v in before.items()):
            raise Failed("The single manual preparation changed a draft, evidence or authority journal.")
        rows=job_rows()
        if len(rows)!=1 or rows[0][2:]!=("pending",0,None):
            raise Failed("Expected one never-launched pending local descriptor.")
        with owner(workspace,runtime) as send:
            opened=send("read_overview",query)
            if (opened.get("state")!="pending_investigations" or len(opened["rows"])!=1 or
                    opened["rows"][0].get("id")!=rows[0][0] or opened["rows"][0].get("receipt")!=rows[0][1] or
                    opened["rows"][0].get("state")!="current"):
                raise Failed("Cold packaged owner did not recover the one exact local descriptor.")
            recovered=send("read_overview",{**query,"scope":"pending-investigation","id":rows[0][0]})
            if recovered.get("packet",{}).get("packet")!=first:
                raise Failed("Cold packaged owner changed the exact unsent Markdown.")
        if journals(workspace)!=first_bytes:raise Failed("The read-only owner lookup changed local journals.")
        current_label="Reopen local packet · Revision 1"
        old_label="Read earlier local packet · Revision 1"
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,pending_label)
            ui.activate(process,window,keyboard,current_label)
            if current_markdown()!=first:raise Failed("Cold ordinary reopen changed the retained packet.")
            saved_file.unlink()
            select_native_artifact_folder(ui,process,window,keyboard,export_folder,"Markdown",
                trigger="Export private packet…",selected_home=xdg["HOME"])
            ui.wait(process,lambda:ui.has_status(window,"Saved ProductBrain-investigation.md privately. Nothing was sent."),"Cold retained packet export did not confirm.")
            if saved_file.read_bytes()!=first.encode("utf-8") or saved_file.stat().st_mode&0o777!=0o600:
                raise Failed("Cold packet export changed exact bytes or permissions.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button(current_label),"Cold packet return did not restore exact row.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button(pending_label),"Pending list did not restore its exact opener.")
            if journals(workspace)!=first_bytes:
                raise Failed("Cold ordinary pending reopen enqueued or modified local work.")
            field=ui.tab_to(process,window,keyboard,lambda:ui.field(window,"When"),"When",required=True)
            if ui.value(field)!=condition:raise Failed("Cold pending editor changed its original saved condition.")
            keyboard.key("ctrl+a");keyboard.key("BackSpace")
            ui.fill(process,window,keyboard,"When",changed,authorized_values={"When":changed},required=True)
            ui.wait(process,lambda:ui.has_status(window,"Unsaved changes"),"Edited pending case was not dirty.")
            if ui.button(window,pending_label,enabled=True) is not None:
                raise Failed("Dirty draft exposed the old pending transfer action.")
            ui.activate(process,window,keyboard,"Save draft")
            ui.wait(process,lambda:ui.has_status(window,"Saved locally · revision 2"),"Explicit draft save did not create revision two.")
            ui.activate(process,window,keyboard,pending_label)
            ui.activate(process,window,keyboard,old_label)
            ui.wait(process,lambda:ui.has_status(window,"Historical local packet. It is not current context. Prepare a fresh investigation before any transfer."),
                    "Older pending packet lacked its historical boundary.")
            if any(ui.button(window,label,enabled=True) is not None for label in ("Select Markdown","Export private packet…")):
                raise Failed("Earlier packet received a current handoff control.")
            def exact_earlier():
                doc=ui.document(window)
                exact=[node for node in ui.nodes(doc) if ui.label(node)=="Earlier investigation Markdown" and
                       ui.has(node,api.STATE_VISIBLE) and ui.has(node,api.STATE_FOCUSABLE)] if doc else []
                return exact[0] if len(exact)==1 else None
            quote=ui.tab_to(process,window,keyboard,exact_earlier,"Earlier investigation Markdown",required=True)
            def exact_old_words():
                node=exact_earlier()
                if node is None or node!=quote:return None
                node.clearCache()
                if not ui.has(node,api.STATE_FOCUSED) or not ui.has(node,api.STATE_SHOWING):return None
                def words(child):
                    try:return " ".join(ui.value(child).split())
                    except Unsupported:return ui.label(child)
                expected=" ".join(first.split())
                leaves=(words(child) for child in ui.nodes(node) if child!=node and child.getChildCount()==0 and ui.has(child,api.STATE_VISIBLE))
                return node if expected in (words(node)," ".join(" ".join(leaves).split())) else None
            ui.wait(process,exact_old_words,"Earlier exact unsent packet wording was unavailable.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button(old_label),"Historical packet return did not restore exact row.")
            keyboard.key("Escape")
            ui.wait(process,lambda:focused_button(pending_label),"Historical list return lost its opener.")
            if (workspace/"investigation-jobs-v1.sqlite3").read_bytes()!=first_bytes["investigation-jobs-v1.sqlite3"]:
                raise Failed("Reading older retained packet changed its pending descriptor.")
            ui.activate(process,window,keyboard,"Prepare investigation")
            new_packet=current_markdown()
            if new_packet==first or changed not in new_packet or "PRIVATE LINKED EVIDENCE" in new_packet:
                raise Failed("New explicit preparation did not use the new exact saved revision.")
            keyboard.key("Escape")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("New local pending packet did not Quit normally.")
        after=journals(workspace)
        if (set(after)!=set(first_bytes) or
                any(after[k]!=v for k,v in first_bytes.items() if k not in {"drafts-v1.sqlite3","investigation-jobs-v1.sqlite3"})):
            raise Failed("Explicit revision and manual preparation altered unrelated journals.")
        final_rows=job_rows()
        if len(final_rows)!=2 or rows[0] not in final_rows or any(row[2:]!=("pending",0,None) for row in final_rows):
            raise Failed("Expected exactly two distinct never-launched descriptors.")
        with owner(workspace,runtime) as send:
            current=send("read_draft",None)["record"]
            if current["revision"]!=2 or current["body"]["cases"][0]["condition"]!=changed:
                raise Failed("Cold owner did not recover the exact deliberate newer draft.")
            current_scope={**initial_scope,"revision":current["revision"],"receipt":current["receipt"]}
            latest=send("read_overview",{**query,**current_scope})
            if ([r["state"] for r in latest.get("rows",[])]!=["current","historical"] or
                    latest["rows"][1]["id"]!=rows[0][0] or
                    send("read_overview",query)!={"state":"unavailable"}):
                raise Failed("Cold owner did not retain distinct current and historical local packets.")
            for row,expected in zip(latest["rows"],(new_packet,first),strict=True):
                detail=send("read_overview",{**query,**current_scope,"scope":"pending-investigation","id":row["id"]})
                if detail.get("packet",{}).get("packet")!=expected or detail["packet"].get("receipt")!=row["receipt"]:
                    raise Failed("Cold current or earlier pending descriptor lost exact Markdown.")
        if journals(workspace)!=after:raise Failed("Final read-only pending recovery changed local journals.")
        with owner(workspace,runtime) as send:
            review=send("review_investigation_drain",current_scope)
            if review.get("state")!="drain_review" or review.get("pending")!=2 or len(review.get("descriptions",[]))!=2:
                raise Failed("Exact complete drain inventory was unavailable before ordinary review.")
        if journals(workspace)!=after:raise Failed("Drain review changed any local journal.")
        expected=[{**row,"state":"cancelled"} for row in review["descriptions"]]
        def review_pending_descriptions():
            ui.activate(process,window,keyboard,"Inspect exact pending descriptions")
            ui.activate(process,window,keyboard,"Select exact pending descriptions")
            label="Exact pending job descriptions"
            def focused():
                node=ui.field(window,label)
                if node is not None:
                    node.clearCache()
                    if all(ui.has(node,x) for x in (api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED)):return node
                return None
            node=ui.wait(process,focused,"Exact pending descriptions lacked showing keyboard focus.")
            value=json.loads(ui.value(node))
            if value!={"version":1,"purpose":"local cancellation review; not runnable or authorized for transfer","descriptions":review["descriptions"]}:
                raise Failed("Pending exact description review differed from the complete independent owner inventory.")
        def retained_descriptions():
            ui.activate(process,window,keyboard,"Select private descriptions")
            label="Retained private job descriptions"
            def focused():
                node=ui.field(window,label)
                if node is not None:
                    node.clearCache()
                    if all(ui.has(node,x) for x in (api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED)):return node
                return None
            node=ui.wait(process,focused,"Retained private descriptions lacked exact showing keyboard focus.")
            value=json.loads(ui.value(node))
            if value.get("descriptions")!=expected or value.get("purpose")!="local cancellation history; not runnable or authorized for transfer":
                raise Failed("Retained private description export differed from the independently read owner inventory.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,pending_label)
            ui.activate(process,window,keyboard,"Review cancellation of pending work")
            ui.wait(process,lambda:ui.button(window,"Cancel all reviewed pending investigations",enabled=True),"Exact drain confirmation unavailable.")
            review_pending_descriptions()
            ui.activate(process,window,keyboard,"Close cancellation review")
            if journals(workspace)!=after:raise Failed("Closing cancellation review cancelled pending work.")
            ui.activate(process,window,keyboard,"Review cancellation of pending work")
            review_pending_descriptions()
            ui.activate(process,window,keyboard,"Cancel all reviewed pending investigations")
            ui.wait(process,lambda:ui.has_status(window,"Pending investigations cancelled. Their private descriptions remain available. Nothing was sent."),"Explicit cancellation not confirmed.")
            ui.wait(process,lambda:ui.has_status(window,"No pending local investigations for this saved case."),"Cancelled jobs remained in the pending list.")
            retained_descriptions()
            if any(ui.button(window,label,enabled=True) is not None for label in (current_label,old_label,"Export private packet…")):
                raise Failed("Cancelled descriptors retained a current transfer action.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Quit after ordinary cancellation failed.")
        drained=journals(workspace)
        if set(drained)!=set(after) or any(drained[k]!=after[k] for k in after if k!="investigation-jobs-v1.sqlite3"):
            raise Failed("Drain altered other durable authority.")
        if job_rows()!=[(ident,digest,"cancelled",fence,expires) for ident,digest,state,fence,expires in final_rows]:
            raise Failed("Drain did not retain exact original job receipts with cancelled status.")
        with owner(workspace,runtime) as send:
            cold=send("review_investigation_drain",current_scope)
            if cold.get("pending")!=0 or cold.get("descriptions")!=expected:
                raise Failed("Cold drain descriptions changed.")
            if send("prepare_investigation",{k:current_scope[k] for k in ("product","draft","revision","case")})!={"state":"unavailable"}:
                raise Failed("Cancelled descriptor was silently replayed.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process)
            ui.activate(process,window,keyboard,pending_label)
            ui.activate(process,window,keyboard,"Review cancellation of pending work")
            retained_descriptions()
            if ui.button(window,"Cancel all reviewed pending investigations",enabled=True) is not None:
                raise Failed("Cold drained inventory still offered cancellation.")
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Cold retained descriptions did not quit.")
        if journals(workspace)!=drained:raise Failed("Cold drain reads wrote a journal.")
    if journals(parent_workspace)!=parent_before:
        raise Failed("Independent pending investigation changed its existing parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_PENDING_INVESTIGATION_RECOVERY_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_PRIVATE_INVESTIGATION_EXPORT_PASS",flush=True)
    print("PRODUCTBRAIN_ORDINARY_INVESTIGATION_DRAIN_PASS",flush=True)


class LocalWatchQueueObservation:
    """Observe the exact ordinary Settings controls without a full-tree race."""
    SETTLED = "A local refresh is queued. This refresh has not read the selected file yet."
    WAITING = "File edit detected or refresh requested. Waiting for edits to settle."
    STATUS_ROLES = {"status bar", "paragraph", "static", "text", "label"}

    def __init__(self, ui, window):
        self.ui=ui
        self.window=window
        self.document=ui.document(window)
        if self.document is None:raise Failed("Local source access document unavailable.")
        nodes=list(ui.nodes(self.document))
        headings=[n for n in nodes if self._heading(n)]
        actions=[n for n in nodes if self._action(n)]
        status=self._status(nodes,self.SETTLED)
        if len(headings)!=1 or len(actions)!=1 or status is None:
            raise Failed("Exact settled local source controls are not unique.")
        self.heading=headings[0];self.action=actions[0];self.status=status
        if not ui.has(self.action,ui.api.STATE_SENSITIVE):
            raise Failed("Local source refresh was not settled before replacement.")
        # The smallest common ancestor of the unique named heading/status/action
        # is the local source section. Never rediscover in the whole document.
        parent=self.heading.parent
        for _ in range(12):
            if parent is None or parent==self.document:break
            if self._within(self.action,parent) and self._within(self.status,parent):
                self.scope=parent;return
            parent=parent.parent
        raise Failed("Exact local source controls lack an accessible common section.")

    @staticmethod
    def _within(node,ancestor):
        for _ in range(16):
            if node is None:return False
            if node==ancestor:return True
            node=node.parent
        return False

    def _visible(self,node):
        node.clearCache()
        return self.ui.has(node,self.ui.api.STATE_VISIBLE)

    def _heading(self,node):
        return (node.getRoleName()=="heading" and self._visible(node)
                and self.ui.label(node)=="Local source access")

    def _action(self,node):
        return (node.getRoleName()=="push button" and self._visible(node)
                and self.ui.label(node)=="Run queued refresh")

    def _text(self,node,expected):
        if node.getRoleName() not in self.STATUS_ROLES or not self._visible(node):return False
        if self.ui.label(node)==expected:return True
        try:return self.ui.value(node).strip()==expected
        except Unsupported:return False

    def _status(self,nodes,expected):
        found=[n for n in nodes if self._text(n,expected)]
        # WebKit may expose both live region and its child text. Prefer the
        # unique semantic live region, otherwise require one exact text node.
        live=[n for n in found if n.getRoleName()=="status bar"]
        if len(live)==1:return live[0]
        if live:return None
        # Flattened accessible text can appear in both a paragraph and a
        # child node. Accept one exact containing object only, not siblings.
        outer=[n for n in found if all(self._within(other,n) for other in found)]
        return outer[0] if len(outer)==1 else None

    def _rebind(self):
        if not self._within(self.scope,self.document):return False
        nodes=list(self.ui.nodes(self.scope))
        headings=[n for n in nodes if self._heading(n)]
        actions=[n for n in nodes if self._action(n)]
        status=self._status(nodes,self.WAITING)
        if len(headings)!=1 or len(actions)!=1 or status is None:return False
        self.heading=headings[0];self.action=actions[0];self.status=status
        return True

    def _waiting(self):
        if not self._within(self.scope,self.document):
            return None
        if not self._action(self.action) or not self._within(self.action,self.scope):
            return None
        # Check the exact button FIRST, then the previously bound status.
        # A second sensitivity check rejects a render that settled mid-read.
        if self.ui.has(self.action,self.ui.api.STATE_SENSITIVE):return False
        if not self._text(self.status,self.WAITING) or not self._within(self.status,self.scope):
            return None
        if not self._heading(self.heading) or not self._within(self.heading,self.scope):
            return None
        self.action.clearCache()
        return not self.ui.has(self.action,self.ui.api.STATE_SENSITIVE)

    def waiting(self):
        try:
            result=self._waiting()
        except (LookupError,RuntimeError,self.ui.bus_error):
            result=None
        if result is None:
            # A stale accessibility object may be replaced by WebKit. Only
            # rediscover within the prebound exact section, never document-wide.
            if not self._rebind():return None
            result=self._waiting()
        return self.status if result else None


@contextmanager
def qualification_timing(phase):
    # Monotonic duration stays meaningful when parallel lane stdout is buffered.
    # No paths, identities, raw sources or success markers; never catch a gate error.
    start=time.monotonic()
    before=_profile_snapshot()
    print(f"Native phase start: {phase}",flush=True)
    try:
        yield
    finally:
        elapsed=time.monotonic()-start
        print(f"Native phase elapsed: {phase} {elapsed:.3f}s",flush=True)
        metrics=_profile_delta(before)
        if metrics is not None:
            print("Native phase profile: "+json.dumps({"phase":phase,"duration_ms":round(elapsed*1000,3),"metrics":metrics},sort_keys=True),flush=True)


def qualify_managed_workspace_profiles(api,bus_error,binary,cwd,engine):
    """Actual ordinary startup profile selector, not a renderer navigation fixture."""
    from tempfile import TemporaryDirectory
    from base64 import b64encode
    from test_approval_owner_ipc import owner
    parent=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent/".productbrain-draft-smoke").exists()):
        raise Failed("Workspace selector requires the exact unmarked hosted profile.")
    parent_workspace=parent/"org.productbrain.desktop"/"workspace-v1"
    def snapshot(path):
        return {p.name:p.read_bytes() for p in path.glob("*.sqlite3")}
    parent_before=snapshot(parent_workspace)
    with TemporaryDirectory(prefix="pbf-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),
             ("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        env={**os.environ,**xdg}
        app_data=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain"
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Profile test runtime socket path exceeds limit.")
        ui=Desktop(api,bus_error)
        def profile_control(window,label):
            # Profile rows are actual aria-pressed controls. WebKit may
            # expose them as push or toggle buttons; require one exact
            # visible, sensitive, focusable row before a real Tab/Return.
            if label not in {"Workspace A","Workspace B"}:raise Failed("Unexpected synthetic profile control.")
            document=ui.document(window)
            matches=[]
            for node in ui.nodes(document) if document else ():
                node.clearCache()
                if (node.getRoleName() in {"push button","toggle button"} and ui.label(node)==label
                        and all(ui.has(node,state) for state in
                                (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE))):
                    matches.append(node)
            return matches[0] if len(matches)==1 else None
        def choose(process,label,create,damaged=False):
            window=ui.wait(process,lambda:ui.window(process),"Managed-profile app window unavailable.")
            if create and label=="Workspace A":
                # Observe production GUI bootstrap before entering the catalog
                # or creating any owner. The harness did not mkdir app-data.
                try:
                    import stat
                    info=app_data.lstat()
                    secure=(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid()
                            and stat.S_IMODE(info.st_mode)==0o700 and app_data.resolve(strict=True)==app_data)
                except OSError:
                    secure=False
                if not secure:
                    raise Failed("Fresh GUI app-data was not private before opening any workspace.")
                if os.path.lexists(app_data/"workspace-v1") or os.path.lexists(app_data/"profiles-v1"):
                    raise Failed("Fresh GUI bootstrap created workspace or catalog state before owner selection.")
            ui.wait(process,lambda:ui.button(window,"Choose a workspace",enabled=True),"Ordinary workspace selector not exposed.")
            keyboard=ManagedWindow(process)
            ui.activate(process,window,keyboard,"Choose a workspace")
            if damaged:
                ui.wait(process,lambda:ui.has_status(window,"2 private workspace entries are unavailable. Healthy workspaces are still accessible; creating new workspaces is disabled until the catalog is intact."),"Damaged catalog warning unavailable.")
                if ui.button(window,"Create private workspace",enabled=True):raise Failed("Damaged catalog allowed new profile creation.")
                if not all(profile_control(window,name) for name in ("Workspace A","Workspace B")):raise Failed("Healthy profile hidden by unrelated damage.")
            if create:
                try:
                    ui.owner_field_edit(process,window,keyboard,"New workspace name",label,authorized_values={"New workspace name":label})
                except Failed:
                    # Scoped failure evidence, not a different focus or read path.
                    try:
                        named=ui.owner_named_field(window,"New workspace name")
                        print(f"Native workspace-name focus diagnostic: unique named editable target={named is not None}.",flush=True)
                        # Bounded synthetic-root diagnostics only, no path, label
                        # values, or arbitrary accessible text are emitted.
                        statuses={
                            "loading":"Loading private workspace list…",
                            "ready":"Private workspace list ready. New workspace creation available.",
                            "partial":"Private workspace list partially available.",
                            "native_unavailable":"Private workspace list unavailable. Native request failed.",
                            "invalid_reply":"Private workspace list unavailable. Response could not be verified.",
                            "busy":"Updating private workspace selection…",
                        }
                        doc=ui.document(window)
                        known={"Choose a workspace":"launcher","Close workspace chooser":"open_launcher",
                               "Choose your private workspace":"selector","Default workspace · Selected":"default_row",
                               "Workspace list status":"catalog_status","New workspace name":"name_field_or_label",
                               "Create private workspace":"create","Couldn’t choose that private workspace. Your selected workspace is unchanged.":"operation_error"}
                        known.update({value:key for key,value in statuses.items()})
                        allowed_roles={"entry","text","label","static","paragraph","section","panel","landmark","push button","toggle button","status bar","alert","notification","form"}
                        states=(api.STATE_VISIBLE,api.STATE_SHOWING,api.STATE_FOCUSED,api.STATE_EDITABLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE)
                        found=[];sections=[]
                        for node in ui.nodes(doc) if doc else ():
                            node.clearCache();key=known.get(ui.label(node))
                            if key is None and node.getRoleName() in {"paragraph","static","text","label","status bar"}:
                                try:key=known.get(ui.value(node).strip())
                                except Unsupported:pass
                            if key is None:continue
                            role=node.getRoleName()
                            if key=="selector":sections.append(node)
                            found.append((key,role if role in allowed_roles else "other",tuple(ui.has(node,state) for state in states)))
                            if len(found)>=18:break
                        print(f"Native workspace catalog status flags: { {key: any(row[0]==key for row in found) for key in statuses} }",flush=True)
                        print(f"Native workspace selector AX (fixed key,role,visible/showing/focused/editable/sensitive/focusable): {found}",flush=True)
                        # Diagnostic only: unnamed text fields inside the exact
                        # chooser region are never accepted for keyboard input.
                        scoped=[]
                        if len(sections)==1:
                            for node in ui.nodes(sections[0]):
                                node.clearCache();role=node.getRoleName()
                                if role not in {"entry","text"}:continue
                                name=ui.label(node)
                                scoped.append((role,bool(name),name=="New workspace name",tuple(ui.has(node,state) for state in states)))
                                if len(scoped)>=6:break
                        print(f"Native workspace scoped AX entries (role,name present,exact name,state mask): {scoped}",flush=True)
                    except Exception:
                        print("Native workspace selector AX diagnostic unavailable.",flush=True)
                    def directory_flags(path):
                        import stat
                        try:
                            info=path.lstat()
                            return (True,stat.S_ISDIR(info.st_mode),info.st_uid==os.geteuid(),
                                    oct(info.st_mode&0o7777),path.resolve(strict=True)==path)
                        except OSError:return (False,False,False,"n/a",False)
                    print(f"Native synthetic app-data/catalog (exists,regular directory,owner,mode,canonical): {directory_flags(app_data)} / {directory_flags(app_data/'profiles-v1')}",flush=True)
                    raise
                ui.activate(process,window,keyboard,"Create private workspace")
            else:
                ui.tab_to(process,window,keyboard,lambda:profile_control(window,label),label,required=True)
                keyboard.key("Return")
            # The selected chooser closes; the actual subsequent normal
            # entry is available only after the native operation resolves.
            ui.wait(process,lambda:ui.button(window,"Choose a workspace",enabled=True),"Selected private workspace did not return.")
            ui.activate(process,window,keyboard,"Open my product",prefix=True)
            return window,keyboard
        def editor(process,window,keyboard):
            ui.activate(process,window,keyboard,"Open decision draft")
            if ui.button(window,"Choose a workspace",enabled=True):raise Failed("Active scope offered a live profile switch.")
            ui.wait(process,lambda:ui.field(window,"Decision title"),"Managed workspace draft field unavailable.")
        def close(process,window,keyboard):
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Managed workspace normal Quit failed.")
        def make_profile(label,case,outcome):
            with launched(binary,root,env=env) as process:
                window,keyboard=choose(process,label,True);editor(process,window,keyboard)
                for field,value in (("Decision title","Same product title"),("Case name",case),
                                    ("When","Ordinary invited customer"),("Expected outcome",outcome)):
                    node=ui.wait(process,lambda:ui.field(window,field),"Empty profile field unavailable.")
                    if ui.value(node)!="":raise Failed("New managed profile inherited draft wording.")
                    ui.fill(process,window,keyboard,field,value,authorized_values={field:value},required=True)
                ui.activate(process,window,keyboard,"Save draft")
                ui.wait(process,lambda:ui.has_status(window,"Saved locally · revision 1"),"Managed workspace draft did not commit.")
                close(process,window,keyboard)
            hits=[p for p in (app_data/"profiles-v1").iterdir() if p.is_dir() and
                  (p/"profile.json").is_file() and json.loads((p/"profile.json").read_text())["label"]==label]
            if len(hits)!=1:raise Failed("Unique ordinary managed profile publication unavailable.")
            folder=hits[0];ws=folder/"workspace-v1"
            descriptor=json.loads((folder/"profile.json").read_text())
            identity=f"{ws.stat().st_dev:x}:{ws.stat().st_ino:x}"
            if descriptor.get("workspace")!=identity or descriptor.get("id")!=folder.name:
                raise Failed("Managed owner directory identity did not match its published descriptor.")
            if (app_data/"workspace-v1").exists() or (ws/".productbrain.owner.json").exists() or (ws/"local-approvals-v1.sqlite3").exists():
                raise Failed("Managed startup touched default or inherited authority.")
            with owner(ws,runtime) as send:
                record=send("read_draft",None)["record"]
                if json.loads((folder/"product.json").read_text())!={k:record[k] for k in ("product","draft")}:
                    raise Failed("Managed product identity not durably bound.")
            if record["revision"]!=1 or record["body"]["title"]!="Same product title" or record["body"]["cases"][0]["name"]!=case or record["body"]["cases"][0]["outcome"]!=outcome:
                raise Failed("Actual managed profile saved the wrong product.")
            return ws,record
        a,record_a=make_profile("Workspace A","Case A","A retains access")
        with owner(a,runtime) as send:
            source=send("add_evidence",{"caption":"A only.md","bytes":b64encode(b"Only A.\r\n").decode("ascii"),"replaces":None})
            if source.get("state")!="added":raise Failed("Exact A-only evidence unavailable.")
        bytes_a=snapshot(a)
        b,record_b=make_profile("Workspace B","Case B","B can read")
        if a==b or record_a["product"]==record_b["product"] or record_a["draft"]==record_b["draft"]:
            raise Failed("Same-name independent workspaces collided.")
        with owner(b,runtime) as send:
            if send("read_evidence",{"reference":source["reference"],"start_line":None,"end_line":None})!={"state":"missing"}:
                raise Failed("B could read A's exact evidence locator.")
        bytes_b=snapshot(b)
        # Model two genuinely damaged on-disk registrations in this private
        # disposable catalog only; neither receives an owner or is recovered.
        catalog=app_data/"profiles-v1"
        bad=catalog/("d"*32);bad.mkdir(mode=0o700);(bad/"profile.json").write_bytes(b"damaged")
        (bad/"profile.json").chmod(0o600)
        interrupted=catalog/("e"*32);interrupted.mkdir(mode=0o700)
        ws=interrupted/"workspace-v1";ws.mkdir(mode=0o700)
        descriptor=interrupted/"profile.json"
        descriptor.write_text(json.dumps({"version":1,"id":interrupted.name,"label":"Interrupted","workspace":f"{ws.stat().st_dev:x}:{ws.stat().st_ino:x}"}))
        descriptor.chmod(0o600)
        debris=ws/"partial";debris.write_bytes(b"interrupted initialization")
        damaged_before={p:p.read_bytes() for p in (bad/"profile.json",descriptor,debris)}
        with launched(binary,root,env=env) as process:
            window,keyboard=choose(process,"Workspace A",False,damaged=True);editor(process,window,keyboard)
            for field,value in (("Case name","Case A"),("Expected outcome","A retains access")):
                ui.wait(process,lambda:ui.field(window,field) if ui.field(window,field) is not None and ui.value(ui.field(window,field))==value else None,
                        "Cold profile selector reopened the wrong product.")
            close(process,window,keyboard)
        with launched(binary,root,env=env) as process:
            window,keyboard=choose(process,"Workspace B",False,damaged=True);editor(process,window,keyboard)
            ui.wait(process,lambda:ui.field(window,"Case name") if ui.field(window,"Case name") is not None and ui.value(ui.field(window,"Case name"))=="Case B" else None,"Healthy B unavailable after unrelated damage.")
            close(process,window,keyboard)
        if snapshot(a)!=bytes_a or snapshot(b)!=bytes_b or (app_data/"workspace-v1").exists() or any(p.read_bytes()!=v for p,v in damaged_before.items()):
            raise Failed("Profile reentry changed saved journals, damaged records or default workspace.")
        # Another actual owner holds the selected profile; alternate startup
        # must refuse joined/busy scope rather than attach silently.
        with owner(a,runtime) as incumbent:
            current=incumbent("read_draft",None)
            with launched(binary,root,env=env) as process:
                window,keyboard=choose(process,"Workspace A",False,damaged=True)
                def refused():
                    document=ui.document(window)
                    headings=[name for name in ("Start with a decision.","Pick up where you left off.")
                              if document is not None and ui.find(document,name,{"heading"}) is not None]
                    return True if (len(headings)==1 and
                        ui.scoped_alert(window,headings[0],"The local product couldn’t open. Try again when it’s available.") and
                        ui.button(window,"Open my product",prefix=True,enabled=True) is not None and
                        ui.button(window,"Open decision draft") is None) else None
                ui.wait(process,refused,"Locked managed workspace was not refused.")
                if incumbent("read_draft",None)!=current:raise Failed("Denied profile disturbed live incumbent.")
                ui.activate(process,window,keyboard,"Quit")
                if process.wait(timeout=9)!=0:raise Failed("Quit from denied managed profile failed.")
            if incumbent("read_draft",None)!=current:raise Failed("Denied profile disturbed its existing owner.")
        if snapshot(a)!=bytes_a or snapshot(b)!=bytes_b or (app_data/"workspace-v1").exists():
            raise Failed("Locked profile refusal changed stored content.")
        if any(p.read_bytes()!=v for p,v in damaged_before.items()):raise Failed("Damaged registrations were mutated.")
    if snapshot(parent_workspace)!=parent_before:raise Failed("Managed profile proof changed incumbent parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_MANAGED_WORKSPACE_PROFILES_PASS",flush=True)


def qualify_historical_import(api,bus_error,binary,cwd,engine):
    """Ordinary installed picker, three historical formats, isolated profile and exact citation restart."""
    from tempfile import TemporaryDirectory
    from hashlib import sha256
    from base64 import b64decode
    from test_historical_import import rebuild
    from engine.python.historical_import import inspect_import
    from test_approval_owner_ipc import owner
    parent=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent/".productbrain-draft-smoke").exists()):
        raise Failed("Historical import requires the exact unmarked hosted profile.")
    parent_ws=parent/"org.productbrain.desktop"/"workspace-v1"
    def stores(ws):return {p.name:p.read_bytes() for p in ws.glob("*.sqlite3")}
    prior=stores(parent_ws)
    title="Choose a historical ProductBrain archive or Lab export"
    class ImportPicker(ManagedWindow):
        def __init__(self,process,window_id):self.process,self.id=process,window_id;self.check()
        def check(self,*,active=True):
            if (self.process.poll() is not None or x11("getwindowpid",self.id)!=str(self.process.pid)
                or x11("getwindowname",self.id)!=title or (active and x11("getactivewindow")!=self.id)):
                raise Failed("Historical import picker identity changed.")
    with TemporaryDirectory(prefix="pbi-",dir=cwd.resolve().parent) as folder:
        root=Path(folder).resolve()
        xdg={key:str(root/leaf) for key,leaf in (("HOME","home"),("XDG_CACHE_HOME","cache"),("XDG_CONFIG_HOME","config"),
             ("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        env={**os.environ,**xdg};app=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop";default=app/"workspace-v1"
        runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain"
        if len(os.fsencode(runtime/("0"*32+".sock")))>107:raise Failed("Historical import runtime path exceeds socket limit.")
        files={key:rebuild(key,root) for key in ("v1","v2","lab")}
        source_bytes={k:p.read_bytes() for k,p in files.items()}
        ui=Desktop(api,bus_error)
        def settings(process,window,keyboard):
            ui.activate(process,window,keyboard,"Settings")
            ui.wait(process,lambda:ui.find(ui.document(window),"Workspace settings",{"heading"}),"Historical import settings not exposed.")
        def visible_source(window,label,expected):
            doc=ui.document(window)
            for node in ui.nodes(doc) if doc else ():
                if ui.label(node)!=label or not ui.has(node,api.STATE_VISIBLE):continue
                for child in (node,*ui.nodes(node)):
                    try:
                        if expected in ui.value(child) or expected in ui.label(child):return child
                    except Unsupported:
                        if expected in ui.label(child):return child
            return None
        def finish(process,window,keyboard):
            ui.activate(process,window,keyboard,"Quit")
            if process.wait(timeout=9)!=0:raise Failed("Historical import normal Quit failed.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process);finish(process,window,keyboard)
        before=stores(default)
        def root_flags():
            try:
                info=app.lstat();return (app.is_dir() and not app.is_symlink(),info.st_uid==os.geteuid(),oct(info.st_mode&0o777),(app/"profiles-v1").exists())
            except OSError:return (False,False,"n/a",False)
        print(f"Native historical synthetic app root (directory,owner,mode,profiles): {root_flags()}",flush=True)
        def review_region(window):
            doc=ui.document(window)
            hits=[n for n in ui.nodes(doc) if ui.label(n)=="Historical workspace import" and ui.has(n,api.STATE_VISIBLE)] if doc else []
            return hits[0] if len(hits)==1 else None
        def exact_inventory(window,expected):
            area=review_region(window)
            if area is None or ui.find(area,"Review new workspace",{"heading"}) is None:return None
            def literal(node):
                try:return " ".join(ui.value(node).split()) or ui.label(node)
                except Unsupported:return ui.label(node)
            for node in ui.nodes(area):
                if node.getRoleName() not in {"paragraph","status bar","text","label","static"} or not ui.has(node,api.STATE_VISIBLE):continue
                if literal(node)==expected:return node
                leaves=[literal(child) for child in ui.nodes(node) if child!=node and child.getChildCount()==0 and ui.has(child,api.STATE_VISIBLE)]
                if " ".join(" ".join(leaves).split())==expected:return node
            return None
        if "drafts-v1.sqlite3" not in before or not set(before)<={"drafts-v1.sqlite3","evidence-v1.sqlite3"}:raise Failed("Unexpected initial authority journal.")
        with launched(binary,root,env=env) as process:
            window,keyboard=enter(ui,process);settings(process,window,keyboard)
            def pick(selected,cancel=False):
                label="Review archive for import"
                ui.activate(process,window,keyboard,label)
                def dialog():
                    apps=[app for app in api.Registry.getDesktop(0) if app.get_process_id()==process.pid]
                    matches=[n for app in apps for n in ui.nodes(app) if ui.label(n)==title and n.getRoleName() in {"file chooser","dialog","frame"} and ui.has(n,api.STATE_VISIBLE)]
                    return matches[0] if len(matches)==1 else None
                def picker():
                    try:
                        active=x11("getactivewindow")
                        if active!=keyboard.id and x11("getwindowpid",active)==str(process.pid) and x11("getwindowname",active)==title and dialog() is not None:
                            return ImportPicker(process,active)
                    except Unsupported:return None
                    return None
                native=ui.wait(process,picker,"Exact native historical archive picker unavailable.",unsupported=True)
                if cancel:native.key("Escape")
                else:
                    def exact_archive():return selected.resolve(strict=True)==selected and selected.parent==root and selected.read_bytes()==source_bytes[selected.stem]
                    if not exact_archive():raise Failed("Synthetic archive selection changed.")
                    def location():return gtk_location_field(ui,dialog())
                    if location() is None:native.key("ctrl+l")
                    field=ui.wait(process,location,"Historical picker Location unavailable.",unsupported=True)
                    def owns():
                        native.check();return location()==field
                    if not owns():raise Failed("Historical picker lost focused Location.")
                    native.key("ctrl+a")
                    if not owns():raise Failed("Historical picker lost exact field.")
                    x11("type","--clearmodifiers","--delay","18","--",str(selected))
                    def exact():return owns() and ui.value(field)==str(selected) and exact_archive()
                    ui.wait(process,lambda:True if exact() else None,"Exact synthetic archive path not observed.")
                    accept_legacy_location(native,exact,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,
                        lambda predicate,reason,**kw:ui.wait(process,predicate,reason,**kw))
                ui.wait(process,lambda:True if dialog() is None and x11("getactivewindow")==keyboard.id else None,"Historical picker did not restore exact application window.")
                keyboard.check()
            pick(files["v1"],cancel=True)
            ui.wait(process,lambda:ui.has_status(window,"No supported sealed archive was selected. Nothing was imported."),"Import cancellation not visible.")
            if (app/"profiles-v1").exists():raise Failed("Picker cancellation created a profile.")
            for key in files:
                label="Historical "+key
                pick(files[key])
                count=1 if key=="lab" else 13
                receipt_count=0 if key=="lab" else 1
                review=f"{count} exact source revisions · {receipt_count} historical receipts · no inherited approvals"
                try:
                    ui.wait(process,lambda:exact_inventory(window,review),"Exact historical review inventory unavailable.")
                except Failed:
                    area=review_region(window)
                    flags={"region":area is not None,"review_heading":bool(area is not None and ui.find(area,"Review new workspace",{"heading"}) is not None),
                           "exact_inventory":exact_inventory(window,review) is not None,
                           "cancelled":bool(ui.has_status(window,"No supported sealed archive was selected. Nothing was imported.")),
                           "refused":bool(ui.has_status(window,"Selected archive could not be verified. Nothing was imported.")),
                           "verification_failure":bool(ui.has_status(window,"This request could not be verified. Your open workspace has not been replaced.")),
                           "publish_control":ui.button(window,"Create private workspace from archive") is not None,
                           "source_unchanged":files[key].is_file() and files[key].resolve(strict=True)==files[key] and files[key].read_bytes()==source_bytes[key]}
                    print(f"Native historical review diagnostic (fixed booleans; root mode): {flags} {root_flags()}",flush=True)
                    raise
                if ui.button(window,"Create private workspace from archive",enabled=True):raise Failed("Historical publish was not explicitly gated.")
                ui.reveal_citation(process,window,keyboard,lambda:ui.document(window),"Exact historical locator 1","historical source preview")
                ui.activate(process,window,keyboard,"Read archived source 1")
                first=inspect_import(files[key])[2]["rows"][0]["content"].decode().splitlines()[0]
                ui.wait(process,lambda:visible_source(window,"Exact archived source preview",first),"Exact archived source was not previewed.")
                ui.owner_field_edit(process,window,keyboard,"New private workspace name",label,authorized_values={"New private workspace name":label})
                confirmation="Create an unapproved draft and copy these exact source revisions. Preserve unsupported fields as historical only."
                def checkbox():
                    area=review_region(window)
                    matches=[]
                    for node in ui.nodes(area) if area is not None else ():
                        if node.getRoleName()=="check box" and ui.label(node)==confirmation:
                            node.clearCache()
                            if all(ui.has(node,flag) for flag in (api.STATE_VISIBLE,api.STATE_SENSITIVE,api.STATE_FOCUSABLE)):matches.append(node)
                    return matches[0] if len(matches)==1 else None
                check=ui.tab_to(process,window,keyboard,checkbox,confirmation,required=True)
                def checked(expected):
                    node=checkbox()
                    if node is None or node!=check:return None
                    return node if all(ui.has(node,flag) for flag in (api.STATE_SHOWING,api.STATE_FOCUSED)) and ui.has(node,api.STATE_CHECKED)==expected else None
                ui.wait(process,lambda:checked(False),"Exact historical confirmation was not unchecked and focused.")
                keyboard.key("space")
                ui.wait(process,lambda:checked(True),"Exact historical confirmation did not become checked.")
                ui.wait(process,lambda:ui.button(window,"Create private workspace from archive",enabled=True),"Exact historical publish did not become enabled.")
                ui.activate(process,window,keyboard,"Create private workspace from archive")
                expected="Private workspace created. Save your current work, quit and reopen ProductBrain, then choose "+label+". Imported records are evidence, not approved product knowledge."
                ui.wait(process,lambda:ui.has_status(window,expected),"Ordinary historical import publication not confirmed.",seconds=30)
            finish(process,window,keyboard)
        if stores(default)!=before:raise Failed("Historical import modified the current workspace.")
        roots=list((app/"profiles-v1").iterdir())
        profiles={json.loads((p/"profile.json").read_text())["label"]:p for p in roots if p.is_dir()}
        if set(profiles)!={"Historical v1","Historical v2","Historical lab"}:raise Failed("Unexpected historical profile inventory.")
        products=set()
        for key,selected in files.items():
            label="Historical "+key;profile=profiles[label];ws=profile/"workspace-v1"
            manifest=json.loads((profile/"historical-not-authority"/"manifest.json").read_text())
            if (profile/"historical-not-authority"/"original.archive").read_bytes()!=source_bytes[key] or manifest.get("archive_sha256")!=sha256(source_bytes[key]).hexdigest():
                raise Failed("Historical source bytes were not preserved.")
            if set(stores(ws))!={"drafts-v1.sqlite3","evidence-v1.sqlite3"}:raise Failed("Historical authority copied into active store.")
            with launched(binary,root,env=env) as process:
                window=ui.wait(process,lambda:ui.window(process),"Historical profile app unavailable.")
                keyboard=ManagedWindow(process)
                ui.activate(process,window,keyboard,"Choose a workspace")
                ui.wait(process,lambda:ui.has_status(window,"Private workspace list ready. New workspace creation available."),"Exact cold historical workspace catalog not ready.")
                def profile_control(name):
                    doc=ui.document(window);hits=[]
                    for node in ui.nodes(doc) if doc else ():
                        if node.getRoleName() not in {"push button","toggle button"} or ui.label(node)!=name:continue
                        node.clearCache()
                        if all(ui.has(node,state) for state in (api.STATE_VISIBLE,api.STATE_FOCUSABLE,api.STATE_SENSITIVE)):hits.append(node)
                    return hits[0] if len(hits)==1 else None
                catalog=("Default workspace · Selected","Historical v1","Historical v2","Historical lab")
                ui.wait(process,lambda:True if all(profile_control(name) is not None for name in catalog) else None,"Cold historical catalog lost an exact profile or selected default.")
                ui.tab_to(process,window,keyboard,lambda:profile_control(label),label,required=True);keyboard.key("Return")
                ui.wait(process,lambda:ui.button(window,"Choose a workspace",enabled=True),"Private historical chooser did not return.")
                ui.activate(process,window,keyboard,"Open my product",prefix=True)
                ui.activate(process,window,keyboard,"Open decision draft")
                for field in ("When","Expected outcome"):
                    node=ui.wait(process,lambda:ui.field(window,field),"Historical draft field unavailable.")
                    if ui.value(node)!="":raise Failed("Historical owner policy silently imported.")
                settings(process,window,keyboard)
                ui.activate(process,window,keyboard,"View imported history")
                ui.wait(process,lambda:ui.find(ui.document(window),"Imported historical records",{"heading"}),"Cold ordinary imported history unavailable.")
                ui.reveal_citation(process,window,keyboard,lambda:ui.document(window),"Exact historical locator 1","historical import")
                ui.activate(process,window,keyboard,"Read imported source 1")
                expected=inspect_import(selected)[2]["rows"][0]["content"].decode().splitlines()[0]
                ui.wait(process,lambda:visible_source(window,"Exact imported source text",expected),"Exact imported citation not exposed.")
                finish(process,window,keyboard)
            with owner(ws,runtime) as send:
                saved=send("read_draft",None)["record"]
                if saved["product"] in products or saved["body"]["cases"][0]["outcome"] is not None:raise Failed("New imported scope was not unapproved and independent.")
                products.add(saved["product"])
                history=send("read_imported_history",None)
                if history.get("state")!="imported_history" or history.get("sources")!=manifest["sources"]:raise Failed("Cold historical mapping mismatch.")
                for mapping in history["sources"]:
                    reply=send("read_evidence",{"reference":mapping["current_reference"],"start_line":None,"end_line":None})
                    if reply.get("state")!="passage" or sha256(b64decode(reply["passage"]["bytes"])).hexdigest()!=mapping["content_sha256"]:
                        raise Failed("Exact historical citation bytes changed.")
            if selected.read_bytes()!=source_bytes[key] or set(stores(ws))!={"drafts-v1.sqlite3","evidence-v1.sqlite3"}:
                raise Failed("Historical source or authority integrity changed.")
        if stores(default)!=before:raise Failed("Cold historical opens modified original workspace.")
    if stores(parent_ws)!=prior:raise Failed("Historical import modified incumbent parent.")
    print("PRODUCTBRAIN_ORDINARY_HISTORICAL_IMPORT_PASS",flush=True)

def qualify_local_lifecycle(api,bus_error,binary,cwd,engine):
    """Ordinary native local activity and WM return/close/Quit; no physical suspend."""
    from tempfile import TemporaryDirectory
    parent=Path(os.environ["XDG_DATA_HOME"]).resolve(strict=True)
    if (os.environ.get("GITHUB_ACTIONS")!="true" or parent!=cwd.resolve()/"data"
            or engine!=Path(os.environ.get("PB_APPROVAL_PACKAGED_ENGINE",""))
            or (parent/".productbrain-draft-smoke").exists()):
        raise Failed("Local activity requires an isolated unmarked hosted profile.")
    parent_ws=parent/"org.productbrain.desktop"/"workspace-v1"
    def stores(ws):return {p.name:p.read_bytes() for p in ws.glob("*.sqlite3")}
    parent_before=stores(parent_ws)
    with TemporaryDirectory(prefix="pbl-",dir=cwd.resolve().parent) as temporary:
        root=Path(temporary).resolve()
        xdg={key:str(root/name) for key,name in (("HOME","home"),("XDG_CACHE_HOME","cache"),
             ("XDG_CONFIG_HOME","config"),("XDG_DATA_HOME","data"),("XDG_RUNTIME_DIR","run"),("TMPDIR","tmp"))}
        for value in xdg.values():Path(value).mkdir(mode=0o700)
        env={**os.environ,**xdg};ws=Path(xdg["XDG_DATA_HOME"])/"org.productbrain.desktop"/"workspace-v1"
        identity_file=ws/".productbrain.owner.json";runtime=Path(xdg["XDG_RUNTIME_DIR"])/"productbrain"
        ui=Desktop(api,bus_error)
        @contextmanager
        def session(kind):
            log_path=root/(kind+".log")
            with log_path.open("w+b") as log:
                process=subprocess.Popen([binary],cwd=root,stdin=subprocess.DEVNULL,stderr=log,env=env)
                try:yield process,log
                finally:
                    if process.poll() is None:
                        process.terminate()
                        try:process.wait(timeout=3)
                        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=2)
        def check_status(process,window,keyboard,returned=False):
            ui.activate(process,window,keyboard,"Check local activity")
            def seen(text):
                doc=ui.document(window)
                return ui.visible_exact_text(doc,text) if doc is not None else None
            ui.wait(process,lambda:seen("Window visible"),"Native local window state unavailable.")
            ui.wait(process,lambda:background_off_status(ui,window),"Background Off status missing.")
            ui.wait(process,lambda:seen("Next scheduled scope: None. Selected-file checks stay in Sources."),"Unexpected background schedule.")
            choices=("Active local link observed (Internet not checked)","No active local link observed (Internet not checked)","Local link unknown (Internet not checked)")
            ui.wait(process,lambda:True if any(seen(text) for text in choices) else None,"Bounded local link status unavailable.")
            choices=("No resume observed between available checks","Resume observed during this session","Sleep and resume state unknown")
            ui.wait(process,lambda:True if any(seen(text) for text in choices) else None,"Suspend observation status unavailable.")
            def actual_time():
                doc=ui.document(window)
                if doc is None:return None
                for node in ui.nodes(doc):
                    if not ui.has(node,api.STATE_VISIBLE):continue
                    value=ui.label(node)
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z",value):
                        try:value=ui.value(node).strip()
                        except Unsupported:continue
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z",value):
                        stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
                        if abs((datetime.now(timezone.utc)-stamp).total_seconds())<60:return True
                return None
            ui.wait(process,actual_time,"Actual last local activity check was not recorded.")
            if returned:
                ui.wait(process,lambda:True if any(seen(text) for text in ("Window focused again after minimize request","Minimize requested")) else None,
                        "Native minimize request was not retained on return.")
        def owner_ended(process,identity,log,reason):
            if process.wait(timeout=9)!=0:raise Failed("Local activity normal window exit failed.")
            end=time.monotonic()+3
            pid=identity["pid"];socket_file=runtime/(identity["incarnation"]+".sock")
            while time.monotonic()<end and (identity_file.exists() or socket_file.exists() or Path(f"/proc/{pid}").exists()):time.sleep(.05)
            if identity_file.exists() or socket_file.exists() or Path(f"/proc/{pid}").exists():
                raise Failed("Window exit did not terminate its local owner.")
            log.flush();log.seek(0)
            expected=("ProductBrain local session ended: "+reason+".").encode()
            if expected not in log.read():raise Failed("Native close versus Quit was not distinguished.")
        with session("close") as (process,log):
            window,keyboard=enter(ui,process)
            owner_before=json.loads(identity_file.read_text());before=stores(ws)
            ui.activate(process,window,keyboard,"Settings");check_status(process,window,keyboard)
            ui.activate(process,window,keyboard,"Minimize ProductBrain")
            def minimized():
                # Actual EWMH hide from the visible window list, not a CSS
                # hidden panel or arbitrary process. No taskbar emulation.
                result=subprocess.run(["/usr/bin/xdotool","search","--onlyvisible","--all","--pid",str(process.pid),"--name","^ProductBrain$"],
                                      capture_output=True,text=True,timeout=3)
                return True if result.returncode==1 and not result.stdout.strip() else None
            ui.wait(process,minimized,"Window manager did not minimize the actual ProductBrain window.")
            if process.poll() is not None or json.loads(identity_file.read_text())!=owner_before or stores(ws)!=before:
                raise Failed("Minimize stopped or modified the open local owner.")
            # Restore the exact existing owned WM toplevel, equivalent to
            # selecting its taskbar entry. Never activate an unknown window.
            keyboard.check(active=False);x11("windowactivate","--sync",keyboard.id);keyboard.check()
            window=ui.wait(process,lambda:ui.window(process),"Exact minimized window did not return.")
            check_status(process,window,keyboard,returned=True)
            if json.loads(identity_file.read_text())!=owner_before or stores(ws)!=before:
                raise Failed("Window return changed owner scope or draft.")
            keyboard.key("alt+F4")
            owner_ended(process,owner_before,log,"window close")
        with session("quit") as (process,log):
            window,keyboard=enter(ui,process)
            identity=json.loads(identity_file.read_text())
            ui.activate(process,window,keyboard,"Quit")
            owner_ended(process,identity,log,"explicit quit")
        if stores(ws)!=before:raise Failed("Close/reopen/Quit modified the local draft.")
    if stores(parent_ws)!=parent_before:raise Failed("Local lifecycle modified the incumbent parent workspace.")
    print("PRODUCTBRAIN_ORDINARY_LOCAL_LIFECYCLE_PASS",flush=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--baseline-engine", type=Path, help="Optional exact installed owner for unmarked approval scenario.")
    parser.add_argument("--same-profile-codex",type=Path,help="Optional hosted-only native Codex chain sharing the installed owner.")
    parser.add_argument("--build-results",action="store_true",help="Hosted-only check approval and independent observed canaries.")
    parser.add_argument("--private-capture-dir",type=Path,
                        help="Optional owner-only existing empty directory for native disposable-app captures.")
    parser.add_argument("--native-first-attachment",action="store_true",help="Hosted exact native file picker and first-citation regression.")
    parser.add_argument("--legacy-picker-only",action="store_true",help="Hosted GTK sealed archive witness in a fresh profile.")
    parser.add_argument("--discovery-picker-only",action="store_true",
                        help="Hosted-only normal GTK folder chooser witness in a fresh private profile.")
    parser.add_argument("--linked-watch-engine",type=Path,help="Exact installed owner for the isolated discovery-profile linked watch witness.")
    parser.add_argument("--missed-local-watch-only",action="store_true",help="Separate fresh hosted discovery and missed leaf notification witness.")
    parser.add_argument('--early-independent-only',action='store_true',help='Reviewed independent early shard with own actual saved parent.')
    parser.add_argument('--early-independent-sharded',action='store_true',help='Original ordinary lane, early phases run on mandatory separately checked shard.')
    args = parser.parse_args()
    if (args.early_independent_only or args.early_independent_sharded) and (
            os.environ.get('PB_ORDINARY_EARLY_SHARD_REVIEWED')!='1' or os.environ.get('GITHUB_ACTIONS')!='true' or
            not args.baseline_engine or args.legacy_picker_only or args.discovery_picker_only or
            args.early_independent_only and (args.early_independent_sharded or args.same_profile_codex or args.build_results or args.private_capture_dir or args.native_first_attachment)):
        parser.error('Early independent shard requires exact reviewed isolated hosted mode.')
    if args.missed_local_watch_only and (not args.discovery_picker_only or not args.linked_watch_engine or os.environ.get("GITHUB_ACTIONS")!="true"):
        parser.error("Missed local watch requires a separate fresh hosted discovery profile and exact installed owner.")
    if args.linked_watch_engine and (not args.discovery_picker_only or os.environ.get("GITHUB_ACTIONS")!="true"):
        parser.error("Linked watch requires the isolated hosted discovery profile.")
    if args.legacy_picker_only and (args.discovery_picker_only or args.baseline_engine or args.same_profile_codex or args.build_results or args.private_capture_dir or args.native_first_attachment or os.environ.get("GITHUB_ACTIONS")!="true"):
        parser.error("Legacy witness requires a separate fresh hosted profile.")
    if args.native_first_attachment and (not args.baseline_engine or os.environ.get("GITHUB_ACTIONS")!="true"):
        parser.error("Native attachment qualification requires hosted installed baseline.")
    if args.discovery_picker_only and (args.native_first_attachment or args.baseline_engine or args.same_profile_codex or args.build_results or
            args.private_capture_dir or os.environ.get("GITHUB_ACTIONS")!="true"):
        parser.error("The native discovery witness is a separate fresh hosted profile.")
    capture=None
    if args.private_capture_dir is not None:
        import stat
        try:
            raw=args.private_capture_dir
            capture=raw.resolve(strict=True)
            info=capture.stat()
            if (not args.baseline_engine or raw!=capture or not stat.S_ISDIR(info.st_mode) or
                    info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700 or any(capture.iterdir())):
                parser.error("Native captures require an absolute, owned, empty 0700 directory and baseline engine.")
        except OSError:
            parser.error("Native capture directory must exist and be private.")
    if args.build_results and (not args.baseline_engine or os.environ.get("GITHUB_ACTIONS")!="true" or
            os.environ.get("PB_ORDINARY_BUILD_CHAIN_SMOKE")!="1"):
        parser.error("Observed builds require the opt-in hosted installed baseline scenario.")
    if os.environ.get("PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE")=="1" and (
            os.environ.get("GITHUB_ACTIONS")!="true" or not args.same_profile_codex or not args.build_results):
        parser.error("Joined packet verification requires hosted Codex and Build qualification.")
    if args.same_profile_codex and not args.baseline_engine:
        parser.error("The native chain requires the same installed baseline scenario.")
    if (os.environ.get("PB_ORDINARY_GUI_SMOKE") != "1" or not os.environ.get("DISPLAY")
            or not os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            or not re.fullmatch(r":[0-9]+(?:\.0)?", os.environ["DISPLAY"])
            or not Path(os.environ.get("XAUTHORITY", "")).is_file()):
        parser.error("Use the disposable CI Xvfb/DBus profile wrapper.")
    try:
        import pyatspi
        from gi.repository import GLib
    except ImportError:
        print("UNVERIFIED: the CI Python interpreter cannot import pyatspi.", file=sys.stderr)
        return 77
    independent=None
    try:
        print("Mode: managed native X11 input; AT-SPI observation only. Physical keyboard unverified.", flush=True)
        pyatspi.setTimeout(1200, 4000)
        binary=args.binary.resolve(strict=True)
        if args.legacy_picker_only:
            with qualification_timing("legacy-picker"):
                qualify_legacy_picker(pyatspi,GLib.Error,binary,Path.cwd())
            return 0
        if args.discovery_picker_only:
            with qualification_timing("missed-local-watch" if args.missed_local_watch_only else "discovery-picker"):
                qualify_discovery_picker(pyatspi,GLib.Error,binary,Path.cwd(),args.linked_watch_engine.resolve(strict=True) if args.linked_watch_engine else None,missed_local_watch=args.missed_local_watch_only)
            return 0
        if args.early_independent_only:
            prepare_owner_test_imports()
            with qualification_timing('early-shard-parent-setup'):
                prepare_early_shard_parent(pyatspi,GLib.Error,binary,Path.cwd())
        else:
            with qualification_timing("ordinary-draft"):
                qualify(pyatspi, GLib.Error, binary, Path.cwd())
        if args.baseline_engine:
            prepare_owner_test_imports()
            # Independent phases use their own disposable profiles; a known
            # native failure may continue only after the incumbent and cleanup
            # fence proves the actual unchanged scope. Baseline remains required.
            from smoke_linux_phase_guard import IndependentFailures, independent_fence, IsolationUnverified
            independent=IndependentFailures((Unsupported,Failed,GLib.Error,OSError,subprocess.TimeoutExpired),Unsupported)
            def run_independent(phase,witness):
                def action():
                    with qualification_timing(phase):
                        witness()
                try:
                    independent.run(phase,lambda:independent_fence(Path.cwd(),phase),action)
                except IsolationUnverified as error:
                    raise Failed("Independent continuation refused: "+str(error)) from error
            if not args.early_independent_sharded:
                run_independent("stable-case-edit",lambda:qualify_stable_case_edit(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
                run_independent("exact-reader-error-return",lambda:qualify_exact_reader_error_return(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
                run_independent("managed-workspace-profiles",lambda:qualify_managed_workspace_profiles(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
                run_independent("historical-import",lambda:qualify_historical_import(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
                run_independent("local-lifecycle",lambda:qualify_local_lifecycle(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
            if args.early_independent_only:return independent.status()
            with qualification_timing("baseline-and-build"):
                qualify_baseline(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True),
                                 args.same_profile_codex.resolve(strict=True) if args.same_profile_codex else None,args.build_results,capture)
        if args.native_first_attachment:
            with qualification_timing("native-attachment"):
                qualify_native_attachment(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            if args.build_results:
                print("PRODUCTBRAIN_ORDINARY_OWNER_FIELD_NAMES_PASS",flush=True)
        if args.baseline_engine:
            with qualification_timing("rename-recovery"):
                qualify_rename_recovery(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            with qualification_timing("product-understanding"):
                qualify_product_case_understanding(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            if args.build_results:
                with qualification_timing("claim-conflict"):
                    qualify_claim_conflict(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
                    qualify_claim_conflict(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True),no_reports=True)
            with qualification_timing("measurement-watch"):
                qualify_measurement_watch(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            with qualification_timing("literal-billing-relationships"):
                qualify_rule_billing_relationships(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            with qualification_timing("pending-investigation-recovery"):
                qualify_pending_investigation(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            with qualification_timing("local-backup-recovery"):
                qualify_local_backup_recovery(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True))
            if args.build_results:
                run_independent("serializer-recovery",lambda:qualify_serializer_recovery(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
            run_independent("scoped-temporal-history",lambda:qualify_scoped_temporal_history(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
            run_independent("fixed-case-matrix",lambda:qualify_fixed_case_matrix(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
            run_independent("feature-approved-retrieval",lambda:qualify_feature_approved_retrieval(pyatspi,GLib.Error,binary,Path.cwd(),args.baseline_engine.resolve(strict=True)))
            if args.same_profile_codex:
                with qualification_timing("project-skill-setup"):
                    qualify_project_skill_setup(pyatspi,GLib.Error,binary,Path.cwd(),args.same_profile_codex.resolve(strict=True))
    except Unsupported as error:
        print(f"UNVERIFIED: {error}", file=sys.stderr)
        return 1 if independent is not None and independent.status()==1 else 77
    except (Failed, GLib.Error, OSError, subprocess.TimeoutExpired) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        if independent is not None:independent.status()
        return 1
    return independent.status() if args.baseline_engine else 0


if __name__ == "__main__":
    sys.exit(main())
