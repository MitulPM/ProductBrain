import stat
import unittest
from unittest.mock import patch
from scripts.b1_guest_suspend import protected_recipient_isolation as iso


def projection():
    status="Uid:\t65533 65533 65533 65533\nGid:\t65533 65533 65533 65533\nGroups:\t65533\n"
    status+="".join(k+":\t"+"0"*16+"\n" for k in ("CapInh","CapPrm","CapEff","CapBnd","CapAmb"))
    status+="NoNewPrivs:\t1\nSeccomp:\t2\n"
    lines=[]
    for i,path in enumerate(sorted(iso.REQUIRED),1):
        fs="proc" if path=="/proc" else "tmpfs" if path in ("/dev","/tmp","/var/tmp") else "ext4"
        flags="rw" if path in iso.WRITABLE else "ro"
        lines.append(f"{i} 0 1:1 / {path} {flags} - {fs} none {flags}")
    objects={k:iso.Pin(1,i,stat.S_IFSOCK if k==iso.BROKER else stat.S_IFREG if k==iso.CONFIG else stat.S_IFDIR)
             for i,k in enumerate(("/","/usr","/data",iso.BROKER,iso.CONFIG),1)}
    return dict(status=status,groups="0::"+iso.CGROUP+"\n",mounts="\n".join(lines),
                namespaces={"mnt":10,"net":11},host_namespaces={"mnt":20,"net":21},
                objects=dict(objects),expected_objects=objects,
                scratch={k:iso.Pin(1,i,stat.S_IFDIR) for i,k in enumerate(("/tmp","/var/tmp","/dev"),10)},
                host_scratch={k:iso.Pin(2,i,stat.S_IFDIR) for i,k in enumerate(("/tmp","/var/tmp","/dev"),10)})


class IsolationProjection(unittest.TestCase):
    def test_exact_projection_not_recipient_qualification(self):
        self.assertEqual(iso.validate(**projection()),{"state":"synthetic_isolation_projection_validated",
            "qualifies_recipient":False,"qualifies_product":False})

    def test_reject_identity_and_permissions(self):
        for before,after in (("Groups:\t65533","Groups:\t65533 0"),("NoNewPrivs:\t1","NoNewPrivs:\t0"),
                             ("Seccomp:\t2","Seccomp:\t0"),("CapEff:\t0000000000000000","CapEff:\t0000000000000001")):
            p=projection();p["status"]=p["status"].replace(before,after)
            with self.assertRaises(iso.Held):iso.validate(**p)
        p=projection();p["groups"]="0::/system.slice/other.service\n"
        with self.assertRaises(iso.Held):iso.validate(**p)

    def test_reject_shared_namespaces_and_objects(self):
        for name in ("mnt","net"):
            p=projection();p["namespaces"][name]=p["host_namespaces"][name]
            with self.assertRaises(iso.Held):iso.validate(**p)
        p=projection();p["objects"][iso.BROKER]=iso.Pin(1,99,stat.S_IFSOCK)
        with self.assertRaises(iso.Held):iso.validate(**p)
        p=projection();p["scratch"]["/tmp"]=p["host_scratch"]["/tmp"]
        with self.assertRaises(iso.Held):iso.validate(**p)

    def test_reject_extra_duplicate_remote_and_writable_mount(self):
        for transform in (lambda s:s+"\n999 0 1:1 / /home rw - ext4 none rw",
                          lambda s:s+"\n"+s.splitlines()[0],
                          lambda s:s.replace("/usr ro - ext4","/usr ro - nfs"),
                          lambda s:s.replace("/usr ro - ext4","/usr rw - ext4"),
                          lambda s:s.replace(iso.CONFIG+" ro",iso.CONFIG+" rw")):
            p=projection();p["mounts"]=transform(p["mounts"])
            with self.assertRaises(iso.Held):iso.validate(**p)

    def test_collector_is_disabled_before_any_proc_or_host_access(self):
        with patch.object(iso.os,"pidfd_open") as pidfd:
            with self.assertRaises(iso.Held):iso.capture(123,65533,65533,{})
            pidfd.assert_not_called()
