import unittest
from pathlib import Path
from scripts.sample_contained_bus import category, configuration, CONTROL, DIAGNOSTIC_CATEGORIES


class ContainedBusTest(unittest.TestCase):
    def test_exact_metadata_categories(self):
        def row(destination, path, interface, member):
            return "\t".join(("mc", "10.1", "4", ":1.2",destination,path,interface,member))
        self.assertEqual(category(row(*CONTROL)), "control")
        self.assertEqual(category(row("org.freedesktop.DBus","/org/freedesktop/DBus",
                                      "org.freedesktop.DBus","Hello")), "bus_housekeeping")
        self.assertEqual(category(row("org.example.Provider","/x",
                                      "org.freedesktop.DBus.Properties","Get")), "other_method")
        self.assertEqual(category(row("org.freedesktop.DBus","/private",
                                      "org.freedesktop.DBus","Hello")), "other_method")
        with self.assertRaises(ValueError):
            category("mc\tmalformed")

    def test_diagnostics_require_exact_static_tuple(self):
        def row(destination, path, interface, member):
            return "\t".join(("mc", "10.1", "4", ":1.2",destination,path,interface,member))
        broker=("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus")
        self.assertEqual(category(row(*broker, "StartServiceByName")), "broker_activation")
        self.assertEqual(category(row(*broker, "RequestName")), "broker_ownership")
        nm=("org.freedesktop.NetworkManager","/org/freedesktop/NetworkManager",
            "org.freedesktop.DBus.Properties")
        self.assertEqual(category(row(*nm,"GetAll")), "network_manager_properties")
        self.assertEqual(category(row(*nm,"Set")), "other_method")
        self.assertEqual(category(row(":1.2",*nm[1:],"GetAll")), "other_method")
        self.assertEqual(category(row(nm[0],nm[1]+"/private",nm[2],"GetAll")), "other_method")
        self.assertEqual(category(row("private.provider","/secret","private.Interface","Secret")),
                         "other_method")
        self.assertNotIn("bus_housekeeping", DIAGNOSTIC_CATEGORIES)

    def test_no_ambient_forwarding_or_activation(self):
        text=configuration(Path("/tmp/private/socket"))
        self.assertIn("<deny own=\"*\"/>",text)
        for forbidden in ("<include", "<includedir", "<servicedir",
                          "<standard_system_servicedirs", "<servicehelper", "tcp:"):
            self.assertNotIn(forbidden,text)
