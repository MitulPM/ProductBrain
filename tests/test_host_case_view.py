from dataclasses import replace
from html.parser import HTMLParser
import unittest

from engine.python.host_case_view import CaseKey, Host, Request, Review, EXTENSION, MIME, UNAVAILABLE, read_resource, view

class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags=[]
    def handle_starttag(self,tag,attrs):
        self.tags.append((tag,dict(attrs)))

class HostCaseViewTests(unittest.TestCase):
    def setUp(self):
        self.key=CaseKey("fixture","firline","r2","guest","owner")
        self.request=Request(self.key,"read",20)
        self.review=Review(self.key,"Firline",'<script>external()</script>',"A guest comments",
                           ("Do not add a paid seat.",),("Earlier invitations are unresolved.",),("notes#text",))
        self.host=Host(True,True,{"extensions":{EXTENSION:{"mimeTypes":[MIME]}}})
        self.resolve=lambda r:self.review
        self.native=lambda k:"productbrain://review/firline/guest/r2"

    def test_payload_parity_and_passive_inert_html(self):
        packet=view(self.request,self.host,now=12,resolve=self.resolve,registered_open=self.native)
        html=packet["resource"]["text"]
        parser=Tags();parser.feed(html)
        self.assertFalse({"script","form","iframe","a","img"} & {tag for tag,_ in parser.tags})
        self.assertIn("&lt;script&gt;external()&lt;/script&gt;",html)
        self.assertIn("Do not add a paid seat.",packet["content"][0]["text"])
        self.assertIn("Do not add a paid seat.",html)
        self.assertIn("Earlier invitations are unresolved.",html)
        self.assertEqual(packet["trusted_action"]["purpose"],"inspect-only")
        self.assertNotIn("productbrain://",html)

    def test_claimed_capability_is_not_support(self):
        unsupported=replace(self.host,app_support_verified=False,native_handler_verified=False)
        packet=view(self.request,unsupported,now=12,resolve=self.resolve,
                    registered_open=lambda k:self.fail("unqualified host"))
        self.assertEqual(set(packet),{"content"})
        self.assertNotIn("trusted_action",view(self.request,self.host,now=12,resolve=self.resolve,
                                             registered_open=lambda k:"https://example.invalid/") )

    def test_expired_crossed_and_resource_reauthorize(self):
        denied=view(self.request,self.host,now=20,resolve=lambda r:self.fail("expiry"),
                    registered_open=lambda k:self.fail("expiry"))
        self.assertEqual(denied["content"][0]["text"],UNAVAILABLE)
        crossed=replace(self.review,key=replace(self.key,authority_epoch="other"))
        self.assertEqual(view(self.request,self.host,now=12,resolve=lambda r:crossed,
                             registered_open=self.native)["content"][0]["text"],UNAVAILABLE)
        uri="ui://productbrain/review-v1/read"
        self.assertIsNotNone(read_resource(uri,self.request,self.host,now=12,resolve=self.resolve))
        self.assertIsNone(read_resource(uri,self.request,self.host,now=12,resolve=lambda r:None))
        self.assertIsNone(read_resource(uri+"/other",self.request,self.host,now=12,resolve=lambda r:self.fail("wrong URI")))
