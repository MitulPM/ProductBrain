"""Unit guards only; does not stand in for installed native GTK."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from smoke_linux_ordinary_gui import DiscoveryPicker, Failed, PICKER_TITLE


class NativePickerGuards(TestCase):
    def test_unverified_focus_or_window_blocks_all_text(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owned folder"
            path.mkdir()
            process=SimpleNamespace(pid=30,poll=lambda:None)
            def trusted(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=trusted) as input:
                picker=DiscoveryPicker(process,"9",path)
                with self.assertRaises(Failed):
                    picker.type_root(lambda:None)
                self.assertFalse(any(call.args[0]=="type" for call in input.call_args_list))
            def wrong(*args):
                return "Different window" if args[0]=="getwindowname" else trusted(*args)
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=wrong) as input:
                with self.assertRaises(Failed):
                    DiscoveryPicker(process,"9",path)
                self.assertFalse(any(call.args[0]=="type" for call in input.call_args_list))

    def test_a_focus_change_after_typing_fails_before_acceptance(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owned folder"
            path.mkdir()
            typed=[]
            def seat(*args):
                if args[0]=="type":
                    typed.append(args[-1])
                    return ""
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,
                        "getactivewindow":"9" if not typed else "20"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat):
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                with self.assertRaises(Failed):
                    picker.type_root(lambda:True)
            self.assertEqual(typed,[str(path)])

    def test_exact_root_is_one_guarded_type_call(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owner-selected notes"
            path.mkdir()
            process=SimpleNamespace(pid=30,poll=lambda:None)
            def seat(*args):
                return "" if args[0]=="type" else {"getwindowpid":"30",
                    "getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat) as x:
                picker=DiscoveryPicker(process,"9",path)
                picker.type_root(lambda:True)
                typed=[c.args for c in x.call_args_list if c.args[0]=="type"]
                self.assertEqual(typed,[("type","--clearmodifiers","--delay","18","--",str(path))])

    def test_lost_field_before_typing_blocks_all_input(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owned folder"
            path.mkdir()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,
                        "getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat) as x:
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                with self.assertRaises(Failed):
                    picker.type_root(mock.Mock(side_effect=[True,False]))
                self.assertFalse(any(c.args[0]=="type" for c in x.call_args_list))

    def test_only_exact_root_and_single_separator_are_accepted(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owner-selected notes"
            path.mkdir()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat):
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                self.assertTrue(picker.location_matches(str(path)))
                self.assertTrue(picker.location_matches(str(path)+"/"))
                for alternative in (str(path)+"//", str(path)+"/.", str(path)+"/../"+path.name,
                                    str(path)+" ", str(path.parent), path.name):
                    self.assertFalse(picker.location_matches(alternative))

    def test_replaced_root_identity_or_symlink_is_denied(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owner-selected notes"
            path.mkdir()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,"getactivewindow":"9"}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat):
                picker=DiscoveryPicker(SimpleNamespace(pid=30,poll=lambda:None),"9",path)
                moved=path.with_name("Original")
                path.rename(moved)
                path.mkdir()
                self.assertFalse(picker.location_matches(str(path)+"/"))
                path.rmdir()
                path.symlink_to(moved,target_is_directory=True)
                with self.assertRaises(Failed):
                    picker.location_matches(str(path)+"/")

    def test_exact_unique_visible_custom_action(self):
        from smoke_linux_ordinary_gui import gtk_discovery_accept_button
        api=SimpleNamespace(STATE_VISIBLE=1,STATE_SHOWING=2,STATE_SENSITIVE=3)
        def button(label, role="push button", states=(1,2,3)):
            return SimpleNamespace(label=label,getRoleName=lambda:role,
                                   clearCache=lambda:None,states=states)
        good=button("Preview folder")
        alternatives=[button("Preview folder",states=(1,2)),button("Cancel"),
                      button("Preview folder",role="entry")]
        ui=SimpleNamespace(api=api,nodes=lambda dialog:dialog,label=lambda n:n.label,
                           has=lambda n,state:state in n.states)
        self.assertIs(gtk_discovery_accept_button(ui,[good,*alternatives]),good)
        self.assertIsNone(gtk_discovery_accept_button(ui,alternatives))
        self.assertIsNone(gtk_discovery_accept_button(ui,[good,button("Preview folder")]))

    def test_explicit_native_click_only_for_exact_folder_and_stable_in_bounds_button(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owned folder"
            path.mkdir()
            process=SimpleNamespace(pid=30,poll=lambda:None)
            button=object()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,
                        "getactivewindow":"9","getwindowgeometry":"WINDOW=9\nX=10\nY=20\nWIDTH=200\nHEIGHT=100",
                        "mousemove":"","getmouselocation":"X=40\nY=45","click":""}[args[0]]
            for name, location, target, bounds, accepted in (
                ("exact",lambda:str(path),lambda:button,lambda b:(20,30,40,30),True),
                ("outside",lambda:str(path),lambda:button,lambda b:(5,30,40,30),False),
                ("wrong location",lambda:str(path.parent),lambda:button,lambda b:(20,30,40,30),False),
                ("missing action",lambda:str(path),lambda:None,lambda b:(20,30,40,30),False),
                ("moved action",lambda:str(path),lambda:button,mock.Mock(side_effect=[(20,30,40,30),(21,30,40,30)]),False),
                ("changed identity",lambda:str(path),mock.Mock(side_effect=[button,button,object()]),lambda b:(20,30,40,30),False),
            ):
                with self.subTest(name=name), mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat) as x:
                    picker=DiscoveryPicker(process,"9",path)
                    if accepted:
                        picker.accept_root(location,target,bounds)
                    else:
                        with self.assertRaises(Failed):
                            picker.accept_root(location,target,bounds)
                    clicks=[c.args for c in x.call_args_list if c.args[0]=="click"]
                    self.assertEqual(clicks,[("click","1")] if accepted else [])


    def test_folder_row_requires_exact_parent_and_selection(self):
        from smoke_linux_ordinary_gui import gtk_discovery_folder_row
        api=SimpleNamespace(STATE_VISIBLE=1,STATE_SHOWING=2,STATE_SELECTED=3,STATE_CHECKED=4)
        def node(label,role,states=(1,2)):
            return SimpleNamespace(label=label,getRoleName=lambda:role,
                                   clearCache=lambda:None,states=states)
        crumb=node("Owned parent","toggle button",(1,2,4))
        folder=node("Selected notes","table cell")
        chosen=node("Selected notes","table cell",(1,2,3))
        ui=SimpleNamespace(api=api,nodes=lambda d:d,label=lambda n:n.label,
                           has=lambda n,state:state in n.states)
        locate=gtk_discovery_folder_row
        self.assertIs(locate(ui,[crumb,folder],"Owned parent","Selected notes"),folder)
        self.assertIsNone(locate(ui,[crumb,folder],"Owned parent","Selected notes",selected=True))
        self.assertIs(locate(ui,[crumb,chosen],"Owned parent","Selected notes",selected=True),chosen)
        self.assertIsNone(locate(ui,[folder],"Owned parent","Selected notes"))
        self.assertIsNone(locate(ui,[node("Owned parent","toggle button"),folder],"Owned parent","Selected notes"))
        self.assertIsNone(locate(ui,[crumb,folder,chosen],"Owned parent","Selected notes"))
        self.assertIsNone(locate(ui,[crumb,node("Selected notes","label")],"Owned parent","Selected notes"))

    def test_guarded_selection_click_refuses_changed_proof(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/"Owned folder"
            path.mkdir()
            process=SimpleNamespace(pid=30,poll=lambda:None)
            button=object()
            def seat(*args):
                return {"getwindowpid":"30","getwindowname":PICKER_TITLE,
                        "getactivewindow":"9","getwindowgeometry":"WINDOW=9\nX=10\nY=20\nWIDTH=200\nHEIGHT=100",
                        "mousemove":"","getmouselocation":"X=40\nY=45","click":""}[args[0]]
            with mock.patch("smoke_linux_ordinary_gui.x11",side_effect=seat) as x:
                picker=DiscoveryPicker(process,"9",path)
                self.assertTrue(picker.parent_matches(str(path.parent)+"/"))
                self.assertFalse(picker.parent_matches(str(path)))
                with self.assertRaises(Failed):
                    picker.click_verified(lambda:button,mock.Mock(side_effect=[True,True,False]),
                                          lambda n:(20,30,40,30))
                self.assertFalse(any(c.args[0]=="click" for c in x.call_args_list))

    def test_exact_visible_alert_is_not_a_status_bar(self):
        from smoke_linux_ordinary_gui import Desktop
        expected="The folder is unavailable or changed. Choose it again to review what can be resumed."
        def node(role,label="",children=(),visible=True):
            return SimpleNamespace(getRoleName=lambda:role,label=label,children=children,visible=visible)
        leaf=node("text",expected)
        alert=node("alert",children=(leaf,))
        def nodes(parent): return parent.children
        doc=node("document",children=(alert,))
        ui=SimpleNamespace(document=lambda w:doc,nodes=nodes,label=lambda n:n.label,
                           value=lambda n:n.label,has=lambda n,s:n.visible,api=SimpleNamespace(STATE_VISIBLE=1))
        self.assertTrue(Desktop.has_alert(ui,None,expected))
        self.assertIsNone(Desktop.has_alert(ui,None,expected+" extra"))
        doc.children=(node("status bar",expected),)
        self.assertIsNone(Desktop.has_alert(ui,None,expected))
        doc.children=(node("alert",children=(leaf,),visible=False),)
        self.assertIsNone(Desktop.has_alert(ui,None,expected))

    def test_recovery_explanation_belongs_to_same_focused_action(self):
        from smoke_linux_ordinary_gui import Desktop
        expected="The folder is unavailable or changed. Choose it again to review what can be resumed."
        api=SimpleNamespace(STATE_VISIBLE=1,STATE_SHOWING=2,STATE_FOCUSED=3)
        button=SimpleNamespace(description=expected,states={1,2,3},clearCache=lambda:None)
        unrelated=SimpleNamespace(description="",states={1,2,3})
        group=SimpleNamespace(getRoleName=lambda:"grouping",label=expected,states={1,2},children=(button,))
        document=SimpleNamespace(children=(group,))
        ui=SimpleNamespace(button=lambda *a,**kw:button,api=api,
                           has=lambda node,state:state in node.states,document=lambda _:document,
                           nodes=lambda node:node.children,label=lambda node:node.label)
        self.assertTrue(Desktop.recovery_description(ui,None,"Choose a folder to preview",expected))
        button.description=""
        self.assertTrue(Desktop.recovery_description(ui,None,"Choose a folder to preview",expected))
        group.children=(unrelated,)
        self.assertIsNone(Desktop.recovery_description(ui,None,"Choose a folder to preview",expected))
        group.children=(button,)
        button.states={1,2}
        self.assertIsNone(Desktop.recovery_description(ui,None,"Choose a folder to preview",expected))
        button.states={1,2,3}
        group.label=expected+" extra"
        self.assertIsNone(Desktop.recovery_description(ui,None,"Choose a folder to preview",expected))


class LocalWatchQueueObservationGuard(TestCase):
    def test_prebound_exact_scope_observes_transition_without_full_document_scan(self):
        from smoke_linux_ordinary_gui import LocalWatchQueueObservation, Unsupported
        api=SimpleNamespace(STATE_VISIBLE=1,STATE_SENSITIVE=2)
        class Node:
            def __init__(self,role,label,parent=None):
                self.role,self.label,self.parent=role,label,parent
                self.children=[]
                self.visible,self.sensitive=True,True
                if parent is not None:parent.children.append(self)
            def getRoleName(self):return self.role
            def clearCache(self):pass
        doc=Node("document web","")
        panel=Node("section","Sources",doc)
        heading=Node("heading","Local source access",panel)
        status=Node("status bar",LocalWatchQueueObservation.SETTLED,panel)
        action=Node("push button","Run queued refresh",panel)
        other=Node("section","Other settings",doc)
        other_status=Node("status bar","Unrelated notice",other)
        after_bind=False
        calls=[]
        def nodes(root):
            calls.append(root)
            # Simulate expensive full-document IPC traversal completing
            # after the transient waiting+disabled render has already ended.
            if root is doc and after_bind:
                status.label=LocalWatchQueueObservation.SETTLED
                action.sensitive=True
            yield root
            for child in root.children:
                yield from nodes(child)
        ui=SimpleNamespace(api=api,bus_error=OSError,document=lambda window:doc,
            nodes=nodes,label=lambda node:node.label,
            value=lambda node:node.label,
            has=lambda node,state:node.visible if state==1 else node.sensitive)
        observer=LocalWatchQueueObservation(ui,object())
        self.assertIs(observer.scope,panel)
        after_bind=True
        status.label=LocalWatchQueueObservation.WAITING
        action.sensitive=False
        calls.clear()
        self.assertIs(observer.waiting(),status)
        self.assertEqual(calls,[])
        # A full-document scan would consume the transient render.
        list(nodes(doc));self.assertTrue(action.sensitive)
        self.assertIsNone(observer.waiting())
        # Wrong-section matching text is never sufficient, even with disabled action.
        other_status.label=LocalWatchQueueObservation.WAITING
        action.sensitive=False
        calls.clear()
        self.assertIsNone(observer.waiting())
        self.assertNotIn(doc,calls)
        # A replaced exact status node can be rediscovered only within scope.
        status.visible=False
        fresh=Node("status bar",LocalWatchQueueObservation.WAITING,panel)
        self.assertIs(observer.waiting(),fresh)
        self.assertNotIn(doc,calls)
        action.sensitive=True
        self.assertIsNone(observer.waiting())
        # WebKit can flatten the live region into nested same-text nodes,
        # even if the containing section has no visible-state flag of its own.
        panel.visible=False
        fresh.visible=False
        paragraph=Node("paragraph",LocalWatchQueueObservation.WAITING,panel)
        Node("static",LocalWatchQueueObservation.WAITING,paragraph)
        action.sensitive=False
        self.assertIs(observer.waiting(),paragraph)
        paragraph.visible=False
        # An unrelated sibling with the same text is ambiguous, not proof.
        second=Node("static",LocalWatchQueueObservation.WAITING,panel)
        self.assertIsNone(observer.waiting())
