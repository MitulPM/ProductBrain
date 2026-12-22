import unittest
from pathlib import Path
from scripts.sample_contained_bus import category, configuration, CONTROL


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

    def test_no_ambient_forwarding_or_activation(self):
        text=configuration(Path("/tmp/private/socket"))
        self.assertIn("<deny own=\"*\"/>",text)
        for forbidden in ("<include", "<includedir", "<servicedir",
                          "<standard_system_servicedirs", "<servicehelper", "tcp:"):
            self.assertNotIn(forbidden,text)
