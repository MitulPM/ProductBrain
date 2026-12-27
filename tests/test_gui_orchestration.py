import unittest
from scripts.b1_guest_suspend import gui_orchestration as o, gui_first_launch_observer as obs, negative_connect_control as neg

class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.record={k:'a'*64 for k in o.ADMISSION_FIELDS-{'candidate','tree','driver_size','budget_seconds','guest_budget_seconds'}}
        self.record.update(candidate='b'*40,tree='c'*40,driver_size=123,budget_seconds=800,guest_budget_seconds=600)
        self.payload=o.canonical([[k,'a'*64] for k in sorted(o.GUEST_PAYLOAD_NAMES)]);self.record['source_manifest_sha256']=o.digest(self.payload)
    def test_canonical_binding_and_strict_budget(self):
        raw=o.admission_bytes(self.record);self.assertEqual(o.parse_admission(raw,o.digest(raw)),self.record)
        self.assertEqual(set(o.payload_binding(self.payload,self.record)),set(o.GUEST_PAYLOAD_NAMES))
        self.assertEqual(o.budget_seconds(0,2400,840,reviewed=True),840)
        for args in ((0,3000,840,True),(0,2400,840,False),(1,0,840,True),(0,2400,900,True)):
            with self.assertRaises(o.Held):o.budget_seconds(*args[:3],reviewed=args[3])
        for edited in (raw+b' ',raw.replace(b'"tree":',b'"extra":'),raw.replace(b'"driver_size":123',b'"driver_size":true')):
            with self.assertRaises(o.Held):o.parse_admission(edited,o.digest(edited))
        with self.assertRaises(o.Held):o.parse_admission(raw,'0'*64)
        with self.assertRaises(o.Held):o.payload_binding(self.payload+b' ',self.record)
        prepared={k:v for k,v in self.record.items() if k not in {'source_manifest_sha256','guest_budget_seconds'}}
        with self.assertRaises(o.Held):o.seal_host(prepared,self.payload,remaining=400)
        raw,sha=o.seal_host(prepared,self.payload,remaining=400,already_booted=True)
        self.assertEqual(o.parse_admission(raw,sha)['guest_budget_seconds'],400)
    def test_only_fixed_held_receipt(self):
        counts={name:1 for name in obs.NAMES}
        ordinary={'state':'ordinary_empty_storage_observed','candidate':self.record['candidate'],'tree':self.record['tree'],
                  'zero_imported_sample_records':True,'quit_writer_released':True,'ordinary_reopen_empty':True,
                  'provider_trace_observed':False,'owned_worker_trace_observed':False,'qualifies_product':False}
        witness={'state':'ordinary_storage_and_syscall_window_observed_routes_held','ordinary':ordinary,
                 'positive_socket_control':True,'trace_loss_zero':True,'event_counts':counts,'post_quit_observation_seconds':2,
                 'fd_object_causality_qualified':False,'delegated_queue_drain_qualified':False,'provider_trace_observed':False,'qualifies_product':False,
                 'direct_socket_taxonomy':obs.domain_held(),'negative_connect_control':neg.held(),'direct_connect_inventory':obs.connect_held()}
        result=o.validate_receipt(witness,self.record);self.assertEqual(result['state'],'ordinary_storage_observed_privacy_held');self.assertFalse(result['qualifies_product'])
        self.assertEqual(result['negative_connect_control'],neg.held())
        positive={"state":"denied_loopback_connect_observed","stage":"none",**{key:True for key in neg.PROOF_FIELDS},
                  "provider_trace_observed":False,"qualifies_product":False}
        result=o.validate_receipt({**witness,'negative_connect_control':positive},self.record)
        self.assertEqual(result['negative_connect_control'],positive)
        self.assertEqual(result['direct_socket_taxonomy'],obs.domain_held())
        self.assertFalse(result['provider_trace_observed'])
        self.assertFalse(result['qualifies_product'])
        connect={'state':'finite_direct_connect_syscalls_observed','stage':'none','product_execs':2,'owned_task_generations':3,
                 'attempts':2,'returned_zero':1,'returned_negative':1,'async_or_interrupted':1,
                 'endpoint_qualified':False,'delegated_qualified':False,'provider_trace_observed':False,'qualifies_product':False}
        result=o.validate_receipt({**witness,'negative_connect_control':positive,'direct_connect_inventory':connect},self.record)
        self.assertEqual(result['direct_connect_inventory'],connect)
        with self.assertRaises(o.Held):o.validate_receipt({**witness,'direct_connect_inventory':connect},self.record)
        with self.assertRaises(o.Held):o.validate_receipt({**witness,'negative_connect_control':positive,'direct_connect_inventory':{**connect,'endpoint_qualified':True}},self.record)
        with self.assertRaises(o.Held):o.validate_receipt({**witness,'negative_connect_control':positive,'direct_connect_inventory':{**connect,'attempts':3}},self.record)
        from scripts.b1_guest_suspend import gui_only_host as h
        raw=h.MARKER+o.canonical({**result,'admission_sha256':'d'*64})+b'\n'+h.TERMINAL+b'\n'
        self.assertEqual(h.receipt(raw,self.record,'d'*64)['negative_connect_control'],positive)
        with self.assertRaises(o.Held):h.receipt(raw.replace(b'"connect_denied":true',b'"connect_denied":false'),self.record,'d'*64)
        with self.assertRaises(o.Held):o.validate_receipt({key:value for key,value in witness.items() if key!='negative_connect_control'},self.record)
        for wrong in ({'qualifies_product':True},{'provider_trace_observed':True},{'event_counts':{}},{'raw':'private'},
                      {'ordinary':{**ordinary,'candidate':'f'*40}},{'trace_loss_zero':False},
                      {'direct_socket_taxonomy':{**obs.domain_held(),'product_execs':2}},
                      {'negative_connect_control':{**neg.held(),'connect_denied':True}},
                      {'negative_connect_control':{**positive,'trace_loss_zero':False}},
                      {'negative_connect_control':{**positive,'provider_trace_observed':True}},
                      {'negative_connect_control':{**positive,'connect_denied':1}},
                      {'negative_connect_control':{**positive,'raw':'private'}}):
            with self.assertRaises(o.Held):o.validate_receipt({**witness,**wrong},self.record)

    def test_entire_host_bundle_preflight_has_fixed_failure_boundaries(self):
        import os
        from pathlib import Path
        import stat
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        from scripts.b1_guest_suspend import host,gui_offline_bundle as bundle,gui_offline_transport as transport
        with TemporaryDirectory() as tmp:
            runner=Path(tmp).resolve();root=runner/'private';root.mkdir(mode=0o700)
            image=root/host.IMAGE_NAME;manifest=root/host.IMAGE_MANIFEST
            image.write_bytes(b'fixture image');manifest.write_bytes(b'fixture manifest')
            image_sha=o.digest(image.read_bytes());base=o.digest(manifest.read_bytes())
            sums=root/'SHA256SUMS';sums.write_text(f'{image_sha} *{host.IMAGE_NAME}\n{base} *{host.IMAGE_MANIFEST}\n')
            signature=root/'SHA256SUMS.gpg';signature.write_bytes(b'synthetic signer receipt')
            iso=root/'gui.iso';iso.write_bytes(b'fixture iso');iso.chmod(0o400)
            keyring=Path('/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg');original_lstat=Path.lstat
            keyring_info=SimpleNamespace(st_mode=stat.S_IFREG|0o644,st_uid=0)
            def stat_path(path):
                if path==keyring:return keyring_info
                return original_lstat(path)
            signer=SimpleNamespace(stdout=f'[GNUPG:] VALIDSIG {host.SIGNER}\n'.encode())
            env={'RUNNER_TEMP':str(runner),o.REVIEW_FLAG:'1','GITHUB_SHA':'a'*40}
            def call(**overrides):
                args=dict(image_sha=image_sha,base_sha=base,package_sha='c'*64,engine_sha='d'*64,
                          job_start=0,now=1,outer_remaining=840);args.update(overrides)
                return o.prepare_host(root,root,**args)
            def held(stage,**overrides):
                with self.assertRaises(o.StageHeld) as error:call(**overrides)
                self.assertEqual(error.exception.stage,stage)
                self.assertEqual(o.held_projection(stage),{'state':'held','stage':stage,'qualifies_product':False})
            with patch.dict(os.environ,env,clear=True),patch.object(Path,'lstat',stat_path),patch.object(host,'guard'),\
                 patch.object(o.subprocess,'run',return_value=signer),patch.object(host,'git',side_effect=lambda *a:b'b'*40+b'\n' if a[0]=='rev-parse' else b'fixture driver'),\
                 patch.object(transport,'create_gui_bundle',return_value=(iso,'e'*64)):
                self.assertEqual(call()[0],iso)
                held('bundle_admission',outer_remaining=1)
                for file,stage in ((sums,'bundle_sums_file'),(signature,'bundle_signature_file'),(manifest,'bundle_manifest_file')):
                    raw=file.read_bytes();file.unlink();held(stage);file.write_bytes(raw)
                # Actual file identity checks are not relaxed for a copied
                # or linked signed cache member.
                signature_link=root/'second-signature';os.link(signature,signature_link)
                held('bundle_signature_file');signature_link.unlink()
                keyring_info.st_mode=stat.S_IFLNK|0o777;held('bundle_keyring_identity')
                keyring_info.st_mode=stat.S_IFREG|0o644;keyring_info.st_uid=1000;held('bundle_keyring_identity')
                keyring_info.st_uid=0;keyring_info.st_mode=stat.S_IFREG|0o664;held('bundle_keyring_permissions')
                keyring_info.st_mode=stat.S_IFREG|0o644
                with patch.object(o.subprocess,'run',side_effect=RuntimeError('private')):held('bundle_signed_image_recheck')
                with patch.object(o.subprocess,'run',return_value=SimpleNamespace(stdout=b'invalid signer')):held('bundle_signer')
                image.write_bytes(b'wrong image');held('bundle_image_rehash');image.write_bytes(b'fixture image')
                with patch.object(host,'git',side_effect=RuntimeError('private')):held('bundle_source_binding')
                with patch.object(transport,'create_gui_bundle',side_effect=o.StageHeld('bundle_solver')):held('bundle_solver')
                with patch.object(transport,'create_gui_bundle',return_value=(root/'wrong.iso','e'*64)):held('bundle_iso_binding')
