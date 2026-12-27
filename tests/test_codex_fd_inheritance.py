import unittest
from unittest.mock import patch
from scripts.smoke_codex_fd_inheritance import allowed_notification,helper_read,METHODS


class FDCharacterizationTest(unittest.TestCase):
    def test_never_respond_to_auth_model_or_server_request(self):
        self.assertTrue(allowed_notification({"method":"thread/started"}))
        for packet in ({"id":1,"method":"thread/started"},{"method":"account/updated"},
                       {"method":"turn/started"},{"method":"item/tool/call"},
                       {"method":"mcpServer/oauthLogin/completed"}):
            self.assertFalse(allowed_notification(packet))
        self.assertNotIn("turn/start",METHODS)

    def test_wrong_reference_does_not_touch_fd(self):
        with patch("scripts.smoke_codex_fd_inheritance.os.dup") as duplicate:
            self.assertIsNone(helper_read(64,123,456,"foreign#text"))
            duplicate.assert_not_called()
