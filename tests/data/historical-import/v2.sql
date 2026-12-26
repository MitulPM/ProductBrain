BEGIN TRANSACTION;
CREATE TABLE embeddings (
            model_key TEXT NOT NULL,
            version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
            dimensions INTEGER NOT NULL CHECK (dimensions > 0),
            vector BLOB NOT NULL,
            content_hash TEXT NOT NULL,
            computed_at TEXT NOT NULL,
            PRIMARY KEY (model_key, version_id)
        );
CREATE TABLE graph_proposal_jobs (
            proposal_id TEXT PRIMARY KEY, digest TEXT NOT NULL, receipt TEXT NOT NULL
        );
INSERT INTO "graph_proposal_jobs" VALUES('agent-demo-e26d3215d3854ed7dcb4','979c51635cda09b93e0f84b127a952ca107bcb55121b2c6f0b33f942d87539da','{"schema_version": "1.0", "status": "ok", "errors": [], "imported": 12, "duplicates": 0, "proposal_id": "agent-demo-e26d3215d3854ed7dcb4", "accepted_ids": ["demo-claim-april", "demo-claim-june", "demo-claim-march", "demo-conflict", "demo-june", "demo-login", "demo-march", "demo-regulated", "demo-reversal", "demo-solo", "demo-support"], "skipped_ids": [], "rejected_ids": [], "deferred_ids": [], "applied_at": "2026-12-26T17:48:51.790681+00:00"}');
CREATE TABLE knowledge_evidence_lineage (
    product_id TEXT NOT NULL,
    lineage_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('same_revision', 'revision', 'correction', 'repeated', 'derived', 'independent', 'unknown')),
    subject_evidence_id TEXT NOT NULL,
    related_evidence_id TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    metadata TEXT NOT NULL CHECK (json_valid(metadata) AND json_type(metadata) = 'object'),
    PRIMARY KEY (product_id, lineage_id),
    FOREIGN KEY (product_id, subject_evidence_id) REFERENCES knowledge_passages(product_id, evidence_id),
    FOREIGN KEY (product_id, related_evidence_id) REFERENCES knowledge_passages(product_id, evidence_id)
);
CREATE TABLE knowledge_identities (
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    category TEXT NOT NULL CHECK (category IN ('entity', 'claim', 'relation')),
    identity_id TEXT NOT NULL,
    PRIMARY KEY (product_id, category, identity_id)
);
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','relation','a81d0210acc1044d5ff9cc3855fd7a0dc947d701a1699bc9d88e598570a2d16c');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-login');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','claim','agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','claim','agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','claim','agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','relation','8dd42dd9d73c982986080175f762b29609cde635a204132ac8043d813654a2ab');
INSERT INTO "knowledge_identities" VALUES('fictional-workspace','relation','15d012ce0ee3e906327df9ef46e7a0125eef734412df0f5e31f652bfe64bea66');
CREATE TABLE knowledge_lineage_basis (
    product_id TEXT NOT NULL,
    lineage_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (product_id, lineage_id, evidence_id),
    FOREIGN KEY (product_id, lineage_id) REFERENCES knowledge_evidence_lineage(product_id, lineage_id),
    FOREIGN KEY (product_id, evidence_id) REFERENCES knowledge_passages(product_id, evidence_id)
);
CREATE TABLE knowledge_passages (
    product_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    start_line INTEGER,
    end_line INTEGER,
    quote TEXT,
    PRIMARY KEY (product_id, evidence_id),
    FOREIGN KEY (product_id, version_id)
        REFERENCES knowledge_source_versions(product_id, version_id) ON DELETE CASCADE,
    CHECK ((start_line IS NULL AND end_line IS NULL) OR
           (start_line IS NOT NULL AND end_line IS NOT NULL AND start_line >= 1 AND end_line >= start_line))
);
INSERT INTO "knowledge_passages" VALUES('','1f985cb45ab76a43509988c67e298305e35b5983abccf11ed6c9b6c775d75385#text','1f985cb45ab76a43509988c67e298305e35b5983abccf11ed6c9b6c775d75385','text',NULL,NULL,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78#text','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78','text',4,4,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0#text','3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7#text','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897#text','55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994#text','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3#text','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90#text','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7#text','994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9#text','b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1#text','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1','text',3,3,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d#text','d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d','text',4,4,NULL);
INSERT INTO "knowledge_passages" VALUES('fictional-workspace','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51#text','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51','text',3,3,NULL);
CREATE TABLE knowledge_products (
    product_id TEXT PRIMARY KEY NOT NULL
);
INSERT INTO "knowledge_products" VALUES('');
INSERT INTO "knowledge_products" VALUES('fictional-workspace');
CREATE TABLE knowledge_projection (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    workspace_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (generation >= 0),
    projected_generation INTEGER NOT NULL CHECK (projected_generation BETWEEN 0 AND generation)
, incarnation TEXT NOT NULL DEFAULT '');
INSERT INTO "knowledge_projection" VALUES(1,'c9d4a14375cd64e29eb490c30dcfa694',0,0,'5d571ee3ee1a8a366cbcc65e6da7645c');
CREATE TABLE knowledge_projection_limits (
    version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    PRIMARY KEY (version_id, code)
);
INSERT INTO "knowledge_projection_limits" VALUES('1f985cb45ab76a43509988c67e298305e35b5983abccf11ed6c9b6c775d75385','unclassified_product');
INSERT INTO "knowledge_projection_limits" VALUES('210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78','untyped_endpoint');
INSERT INTO "knowledge_projection_limits" VALUES('6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3','untyped_endpoint');
INSERT INTO "knowledge_projection_limits" VALUES('c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1','untyped_endpoint');
INSERT INTO "knowledge_projection_limits" VALUES('ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51','untyped_endpoint');
CREATE TABLE knowledge_revision_evidence (
    product_id TEXT NOT NULL,
    category TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY (product_id, category, identity_id, revision_id, evidence_id),
    FOREIGN KEY (product_id, category, identity_id, revision_id)
        REFERENCES knowledge_revisions(product_id, category, identity_id, revision_id) ON DELETE CASCADE,
    FOREIGN KEY (product_id, evidence_id)
        REFERENCES knowledge_passages(product_id, evidence_id) ON DELETE CASCADE
);
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','relation','a81d0210acc1044d5ff9cc3855fd7a0dc947d701a1699bc9d88e598570a2d16c','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-login','3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0','3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','claim','agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june','55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897','55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','claim','agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','relation','a81d0210acc1044d5ff9cc3855fd7a0dc947d701a1699bc9d88e598570a2d16c','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','claim','agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march','994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7','994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9','b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','relation','8dd42dd9d73c982986080175f762b29609cde635a204132ac8043d813654a2ab','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated','d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d','d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-login','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51#text');
INSERT INTO "knowledge_revision_evidence" VALUES('fictional-workspace','relation','15d012ce0ee3e906327df9ef46e7a0125eef734412df0f5e31f652bfe64bea66','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51#text');
CREATE TABLE knowledge_revisions (
    product_id TEXT NOT NULL,
    category TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    previous_revision_id TEXT,
    legacy_version_id TEXT REFERENCES versions(version_id) ON DELETE CASCADE,
    entity_type TEXT,
    predicate TEXT,
    subject_id TEXT,
    object_id TEXT,
    endpoint_category TEXT GENERATED ALWAYS AS ('entity') VIRTUAL,
    effective_at TEXT,
    effective_end TEXT,
    effective_precision TEXT CHECK (effective_precision IN ('day', 'instant')),
    recorded_at TEXT NOT NULL,
    attributes TEXT CHECK (attributes IS NULL OR (json_valid(attributes) AND json_type(attributes) = 'object')),
    applicability TEXT CHECK (applicability IS NULL OR (json_valid(applicability) AND json_type(applicability) = 'object')),
    metadata TEXT NOT NULL CHECK (json_valid(metadata) AND json_type(metadata) = 'object'),
    PRIMARY KEY (product_id, category, identity_id, revision_id),
    FOREIGN KEY (product_id, category, identity_id)
        REFERENCES knowledge_identities(product_id, category, identity_id),
    FOREIGN KEY (product_id, category, identity_id, previous_revision_id)
        REFERENCES knowledge_revisions(product_id, category, identity_id, revision_id),
    FOREIGN KEY (product_id, endpoint_category, subject_id)
        REFERENCES knowledge_identities(product_id, category, identity_id),
    FOREIGN KEY (product_id, endpoint_category, object_id)
        REFERENCES knowledge_identities(product_id, category, identity_id),
    CHECK (previous_revision_id IS NULL OR previous_revision_id <> revision_id),
    CHECK (legacy_version_id IS NOT NULL OR product_id <> ''),
    CHECK ((category = 'entity' AND subject_id IS NULL AND object_id IS NULL AND predicate IS NULL)
        OR (category = 'claim' AND subject_id IS NOT NULL AND object_id IS NULL AND predicate IS NULL)
        OR (category = 'relation' AND subject_id IS NOT NULL AND object_id IS NOT NULL AND predicate IS NOT NULL))
);
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,'210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790620+00:00',NULL,NULL,'{"name": "Regulated team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,'210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790620+00:00',NULL,NULL,'{"name": "Solo team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','relation','a81d0210acc1044d5ff9cc3855fd7a0dc947d701a1699bc9d88e598570a2d16c','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,'210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,'CONTRADICTS','fictional-workspace:7da7e1181e68:demo-solo','fictional-workspace:7da7e1181e68:demo-regulated','2026-04-09',NULL,'day','2026-12-26T17:48:51.790620+00:00',NULL,NULL,'{"legacy_graph_status": "source asserted", "legacy_item_id": "demo-conflict", "legacy_retrieval_edge_id": "0eb0f525854ca7fe24a9618a5ddff0ef8ea6cad581145d0f8bb37f80e41aa30e"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-login','3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0',NULL,'3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0','feature',NULL,NULL,NULL,'2026-03-12',NULL,'day','2026-12-26T17:48:51.790018+00:00',NULL,NULL,'{"name": "Social login"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7',NULL,'394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7','decision',NULL,NULL,NULL,'2026-03-12',NULL,'day','2026-12-26T17:48:51.790335+00:00',NULL,NULL,'{"name": "March login decision"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','claim','agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7',NULL,'394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7',NULL,NULL,'fictional-workspace:7da7e1181e68:demo-march',NULL,'2026-03-12',NULL,'day','2026-12-26T17:48:51.790335+00:00',NULL,NULL,'{"epistemic_status": "source_reported", "legacy_item_id": "demo-claim-march", "statement": "The March login decision deferred a social login pilot to prioritize invitation setup."}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june','55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897',NULL,'55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897','decision',NULL,NULL,NULL,'2026-06-16',NULL,'day','2026-12-26T17:48:51.790196+00:00',NULL,NULL,'{"name": "June login decision"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994',NULL,'5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994','decision',NULL,NULL,NULL,'2026-06-16',NULL,'day','2026-12-26T17:48:51.790394+00:00',NULL,NULL,'{"name": "June login decision"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','claim','agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994',NULL,'5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994',NULL,NULL,'fictional-workspace:7da7e1181e68:demo-june',NULL,'2026-06-16',NULL,'day','2026-12-26T17:48:51.790394+00:00',NULL,NULL,'{"epistemic_status": "source_reported", "legacy_item_id": "demo-claim-june", "statement": "The June login decision approved a limited social login pilot and superseded the March deferral."}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,'6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790569+00:00',NULL,NULL,'{"name": "Regulated team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,'6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790569+00:00',NULL,NULL,'{"name": "Solo team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','relation','a81d0210acc1044d5ff9cc3855fd7a0dc947d701a1699bc9d88e598570a2d16c','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,'6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,'CONTRADICTS','fictional-workspace:7da7e1181e68:demo-solo','fictional-workspace:7da7e1181e68:demo-regulated','2026-04-09',NULL,'day','2026-12-26T17:48:51.790569+00:00',NULL,NULL,'{"legacy_graph_status": "source asserted", "legacy_item_id": "demo-conflict", "legacy_retrieval_edge_id": "8a08cc0abe2a9cb984d24852b0ecf0009aa05e8cf0f9edfe2f565b37c3881577"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90',NULL,'9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90','observation',NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790364+00:00',NULL,NULL,'{"name": "Solo team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','claim','agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90',NULL,'9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90',NULL,NULL,'fictional-workspace:7da7e1181e68:demo-solo',NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790364+00:00',NULL,NULL,'{"epistemic_status": "source_reported", "legacy_item_id": "demo-claim-april", "statement": "Solo teams reported that password setup blocked onboarding."}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march','994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7',NULL,'994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7','decision',NULL,NULL,NULL,'2026-03-12',NULL,'day','2026-12-26T17:48:51.790153+00:00',NULL,NULL,'{"name": "March login decision"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9',NULL,'b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9','observation',NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790231+00:00',NULL,NULL,'{"name": "Solo team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-june','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,'c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,NULL,NULL,NULL,'2026-06-16',NULL,'day','2026-12-26T17:48:51.790660+00:00',NULL,NULL,'{"name": "June login decision"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-march','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,'c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,NULL,NULL,NULL,'2026-06-16',NULL,'day','2026-12-26T17:48:51.790660+00:00',NULL,NULL,'{"name": "March login decision"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','relation','8dd42dd9d73c982986080175f762b29609cde635a204132ac8043d813654a2ab','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,'c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,'SUPERSEDES','fictional-workspace:7da7e1181e68:demo-june','fictional-workspace:7da7e1181e68:demo-march','2026-06-16',NULL,'day','2026-12-26T17:48:51.790660+00:00',NULL,NULL,'{"legacy_graph_status": "source asserted", "legacy_item_id": "demo-reversal", "legacy_retrieval_edge_id": "926e1f8d4e02528684eca059d78fddd05e0995574b7610d8d4c1dfda448d88b1"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-regulated','d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d',NULL,'d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d','observation',NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790302+00:00',NULL,NULL,'{"name": "Regulated team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-login','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,'ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790424+00:00',NULL,NULL,'{"name": "Social login"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','entity','fictional-workspace:7da7e1181e68:demo-solo','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,'ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,NULL,NULL,NULL,'2026-04-09',NULL,'day','2026-12-26T17:48:51.790424+00:00',NULL,NULL,'{"name": "Solo team password setup feedback"}');
INSERT INTO "knowledge_revisions" VALUES('fictional-workspace','relation','15d012ce0ee3e906327df9ef46e7a0125eef734412df0f5e31f652bfe64bea66','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,'ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,'RELATES_TO','fictional-workspace:7da7e1181e68:demo-solo','fictional-workspace:7da7e1181e68:demo-login','2026-04-09',NULL,'day','2026-12-26T17:48:51.790424+00:00',NULL,NULL,'{"legacy_graph_status": "inferred", "legacy_item_id": "demo-support", "legacy_retrieval_edge_id": null}');
CREATE TABLE knowledge_source_versions (
    product_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    previous_version_id TEXT,
    legacy_version_id TEXT UNIQUE REFERENCES versions(version_id) ON DELETE CASCADE,
    content BLOB,
    content_sha256 TEXT,
    effective_at TEXT,
    effective_end TEXT,
    effective_precision TEXT CHECK (effective_precision IN ('day', 'instant')),
    recorded_at TEXT NOT NULL,
    metadata TEXT NOT NULL CHECK (json_valid(metadata) AND json_type(metadata) = 'object'),
    PRIMARY KEY (product_id, version_id),
    UNIQUE (product_id, source_id, version_id),
    FOREIGN KEY (product_id, source_id) REFERENCES knowledge_sources(product_id, source_id),
    FOREIGN KEY (product_id, source_id, previous_version_id)
        REFERENCES knowledge_source_versions(product_id, source_id, version_id),
    CHECK ((legacy_version_id IS NOT NULL AND legacy_version_id = version_id AND content IS NULL)
           OR (legacy_version_id IS NULL AND product_id <> '' AND content IS NOT NULL AND content_sha256 IS NOT NULL)),
    CHECK (previous_version_id IS NULL OR previous_version_id <> version_id)
);
INSERT INTO "knowledge_source_versions" VALUES('','pm-guest','1f985cb45ab76a43509988c67e298305e35b5983abccf11ed6c9b6c775d75385',NULL,'1f985cb45ab76a43509988c67e298305e35b5983abccf11ed6c9b6c775d75385',NULL,NULL,'2026-03-02',NULL,'day','2026-12-26T17:48:51.787842+00:00','{"kind": "decision", "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:d9b0b93554af0ef5f3fddc0e3f42d13d9bbc28f0dfb5db9aff070df32491c88e','210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,'210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78',NULL,'1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50','2026-04-09',NULL,'day','2026-12-26T17:48:51.790620+00:00','{"kind": "research", "relative_path": "april.md", "source_effective_at": "2026-04-09", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:e1545e48d265de60b2b1029085ef1470f4f6d3eadf7606eab7c5321eb442ab22','3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0',NULL,'3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0',NULL,'d01223954f52430098fc4dacf5cc32f834a9e214e2fefa2670c971c164477a36','2026-03-12',NULL,'day','2026-12-26T17:48:51.790018+00:00','{"kind": "decision", "relative_path": "march.md", "source_effective_at": "2026-03-12", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd','394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7',NULL,'394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7',NULL,'d01223954f52430098fc4dacf5cc32f834a9e214e2fefa2670c971c164477a36','2026-03-12',NULL,'day','2026-12-26T17:48:51.790335+00:00','{"kind": "decision", "relative_path": "march.md", "source_effective_at": "2026-03-12", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:775e0d3cb22cee4f95fe9bf57dff01fe5d0a49c29317b74145f9c547c88963a7','55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897',NULL,'55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897',NULL,'3f43573ea476c5c99dbe4a826fc9cc832b6f3aab06b05ed162b66e588c81f50d','2026-06-16',NULL,'day','2026-12-26T17:48:51.790196+00:00','{"kind": "decision", "relative_path": "june.md", "source_effective_at": "2026-06-16", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1','5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994',NULL,'5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994',NULL,'3f43573ea476c5c99dbe4a826fc9cc832b6f3aab06b05ed162b66e588c81f50d','2026-06-16',NULL,'day','2026-12-26T17:48:51.790394+00:00','{"kind": "decision", "relative_path": "june.md", "source_effective_at": "2026-06-16", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:07bf3abff7b4defd2a8484a3eefc8ab37df2a8312e552b498501cd7083239640','6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,'6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3',NULL,'1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50','2026-04-09',NULL,'day','2026-12-26T17:48:51.790569+00:00','{"kind": "research", "relative_path": "april.md", "source_effective_at": "2026-04-09", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d','9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90',NULL,'9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90',NULL,'1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50','2026-04-09',NULL,'day','2026-12-26T17:48:51.790364+00:00','{"kind": "research", "relative_path": "april.md", "source_effective_at": "2026-04-09", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:993dc6aea4bcabd1eda7ed6a86fcf74f72e1997e4e63822ee4b249a632fc05a1','994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7',NULL,'994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7',NULL,'d01223954f52430098fc4dacf5cc32f834a9e214e2fefa2670c971c164477a36','2026-03-12',NULL,'day','2026-12-26T17:48:51.790153+00:00','{"kind": "decision", "relative_path": "march.md", "source_effective_at": "2026-03-12", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:1f1ec3e4f638860546065eff175bcd38e720efacf98747efb523027a876e5802','b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9',NULL,'b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9',NULL,'1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50','2026-04-09',NULL,'day','2026-12-26T17:48:51.790231+00:00','{"kind": "research", "relative_path": "april.md", "source_effective_at": "2026-04-09", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:f717322084f29082562a432fdc1ec256e1fd165d83181608568ec332d8db5ebb','c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,'c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1',NULL,'3f43573ea476c5c99dbe4a826fc9cc832b6f3aab06b05ed162b66e588c81f50d','2026-06-16',NULL,'day','2026-12-26T17:48:51.790660+00:00','{"kind": "decision", "relative_path": "june.md", "source_effective_at": "2026-06-16", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:abb9e634b7eaacc4297d27ef006b752de8caf3ec830e3a2b71618aa52021aee3','d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d',NULL,'d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d',NULL,'1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50','2026-04-09',NULL,'day','2026-12-26T17:48:51.790302+00:00','{"kind": "research", "relative_path": "april.md", "source_effective_at": "2026-04-09", "source_recorded_at": null, "synthetic": true}');
INSERT INTO "knowledge_source_versions" VALUES('fictional-workspace','agent-span:612b81916e4a9db0040ec1aa56084f2daa5044e5b801508343a721282d8773f9','ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,'ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51',NULL,'1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50','2026-04-09',NULL,'day','2026-12-26T17:48:51.790424+00:00','{"kind": "research", "relative_path": "april.md", "source_effective_at": "2026-04-09", "source_recorded_at": null, "synthetic": true}');
CREATE TABLE knowledge_sources (
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    source_id TEXT NOT NULL,
    PRIMARY KEY (product_id, source_id)
);
INSERT INTO "knowledge_sources" VALUES('','pm-guest');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:d9b0b93554af0ef5f3fddc0e3f42d13d9bbc28f0dfb5db9aff070df32491c88e');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:e1545e48d265de60b2b1029085ef1470f4f6d3eadf7606eab7c5321eb442ab22');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:775e0d3cb22cee4f95fe9bf57dff01fe5d0a49c29317b74145f9c547c88963a7');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:07bf3abff7b4defd2a8484a3eefc8ab37df2a8312e552b498501cd7083239640');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:993dc6aea4bcabd1eda7ed6a86fcf74f72e1997e4e63822ee4b249a632fc05a1');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:1f1ec3e4f638860546065eff175bcd38e720efacf98747efb523027a876e5802');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:f717322084f29082562a432fdc1ec256e1fd165d83181608568ec332d8db5ebb');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:abb9e634b7eaacc4297d27ef006b752de8caf3ec830e3a2b71618aa52021aee3');
INSERT INTO "knowledge_sources" VALUES('fictional-workspace','agent-span:612b81916e4a9db0040ec1aa56084f2daa5044e5b801508343a721282d8773f9');
CREATE TABLE native_legacy_dependencies (
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    version_id TEXT NOT NULL REFERENCES versions(version_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    PRIMARY KEY (product_id, version_id)
);
CREATE TABLE native_proposal_receipts (
    proposal_id TEXT PRIMARY KEY NOT NULL,
    product_id TEXT NOT NULL REFERENCES knowledge_products(product_id),
    digest TEXT NOT NULL,
    receipt TEXT NOT NULL CHECK (json_valid(receipt))
);
CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL,
                checksum TEXT NOT NULL
            );
INSERT INTO "schema_migrations" VALUES(1,'2026-12-26T17:48:51.916138+00:00','6dd97dd08cb2552c4482f5e77ce0b7414978cb55a263432e0cad9045d71905cf');
INSERT INTO "schema_migrations" VALUES(2,'2026-12-26T17:48:51.920505+00:00','3b1b33399f120cfff58f4500d7ab9c54fe776ba7b13f4708eb39682376566446');
INSERT INTO "schema_migrations" VALUES(3,'2026-12-26T17:48:51.922960+00:00','c1cb815d03ed372270b9611807560ce245583d6c9bca6759e12b722bb7cf4453');
CREATE TABLE versions (
                    version_id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL, payload TEXT NOT NULL
                );
INSERT INTO "versions" VALUES('1f985cb45ab76a43509988c67e298305e35b5983abccf11ed6c9b6c775d75385','pm-guest','2026-12-26T17:48:51.787842+00:00','{"date": "2026-03-02", "edges": [], "entities": {}, "id": "pm-guest", "kind": "decision", "state": "accepted", "synthetic": true, "text": "Existing guests stay read-only.\r\nPaid editors can edit.\r\n", "title": "Guest safeguards"}');
INSERT INTO "versions" VALUES('3507e0e8c3ceba62331c9e86293d1a93f51f59e2b01fb4750d06992fb7a19fd0','agent-span:e1545e48d265de60b2b1029085ef1470f4f6d3eadf7606eab7c5321eb442ab22','2026-12-26T17:48:51.790018+00:00','{"date": "2026-03-12", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-login": "Social login"}, "id": "agent-span:e1545e48d265de60b2b1029085ef1470f4f6d3eadf7606eab7c5321eb442ab22", "kind": "decision", "provenance": {"category": "entities", "end_line": 3, "entity_type": "feature", "epistemic_status": "agent_proposed", "item_effective_at": null, "item_id": "demo-login", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "march.md", "review_status": "accepted", "sha256": "d01223954f52430098fc4dacf5cc32f834a9e214e2fefa2670c971c164477a36", "snapshot": "# March onboarding decision\nEffective: 2026-03-12\nThe March login decision deferred a social login pilot to prioritize invitation setup.\n", "source_effective_at": "2026-03-12", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "The March login decision deferred a social login pilot to prioritize invitation setup.", "title": "March onboarding decision"}');
INSERT INTO "versions" VALUES('994b04fbad38b708207de438e74df5524b2df0a514b1507c5721dc8b96a3b9b7','agent-span:993dc6aea4bcabd1eda7ed6a86fcf74f72e1997e4e63822ee4b249a632fc05a1','2026-12-26T17:48:51.790153+00:00','{"date": "2026-03-12", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-march": "March login decision"}, "id": "agent-span:993dc6aea4bcabd1eda7ed6a86fcf74f72e1997e4e63822ee4b249a632fc05a1", "kind": "decision", "provenance": {"category": "entities", "end_line": 3, "entity_type": "decision", "epistemic_status": "agent_proposed", "item_effective_at": null, "item_id": "demo-march", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "march.md", "review_status": "accepted", "sha256": "d01223954f52430098fc4dacf5cc32f834a9e214e2fefa2670c971c164477a36", "snapshot": "# March onboarding decision\nEffective: 2026-03-12\nThe March login decision deferred a social login pilot to prioritize invitation setup.\n", "source_effective_at": "2026-03-12", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "The March login decision deferred a social login pilot to prioritize invitation setup.", "title": "March onboarding decision"}');
INSERT INTO "versions" VALUES('55d811ebab39627a4da869dbce47c8899ef22adf52de0ff263871f33fa3a2897','agent-span:775e0d3cb22cee4f95fe9bf57dff01fe5d0a49c29317b74145f9c547c88963a7','2026-12-26T17:48:51.790196+00:00','{"date": "2026-06-16", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-june": "June login decision"}, "id": "agent-span:775e0d3cb22cee4f95fe9bf57dff01fe5d0a49c29317b74145f9c547c88963a7", "kind": "decision", "provenance": {"category": "entities", "end_line": 3, "entity_type": "decision", "epistemic_status": "agent_proposed", "item_effective_at": null, "item_id": "demo-june", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "june.md", "review_status": "accepted", "sha256": "3f43573ea476c5c99dbe4a826fc9cc832b6f3aab06b05ed162b66e588c81f50d", "snapshot": "# June onboarding decision\nEffective: 2026-06-16\nThe June login decision approved a limited social login pilot and superseded the March deferral.\n", "source_effective_at": "2026-06-16", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "The June login decision approved a limited social login pilot and superseded the March deferral.", "title": "June onboarding decision"}');
INSERT INTO "versions" VALUES('b8784a3bda043a1813d6063e31fcd0009a7e8898c20895acdea9d6a204b4d2a9','agent-span:1f1ec3e4f638860546065eff175bcd38e720efacf98747efb523027a876e5802','2026-12-26T17:48:51.790231+00:00','{"date": "2026-04-09", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-solo": "Solo team password setup feedback"}, "id": "agent-span:1f1ec3e4f638860546065eff175bcd38e720efacf98747efb523027a876e5802", "kind": "research", "provenance": {"category": "entities", "end_line": 3, "entity_type": "observation", "epistemic_status": "agent_proposed", "item_effective_at": null, "item_id": "demo-solo", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "april.md", "review_status": "accepted", "sha256": "1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50", "snapshot": "# April onboarding interviews\nEffective: 2026-04-09\nSolo teams reported that password setup blocked onboarding.\nRegulated teams reported that password setup helped them confirm workspace access.\n", "source_effective_at": "2026-04-09", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "Solo teams reported that password setup blocked onboarding.", "title": "April onboarding interviews"}');
INSERT INTO "versions" VALUES('d11a905a8691bf951fa08884523cf7258f11c426942b94e1eeeb13070d24e42d','agent-span:abb9e634b7eaacc4297d27ef006b752de8caf3ec830e3a2b71618aa52021aee3','2026-12-26T17:48:51.790302+00:00','{"date": "2026-04-09", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-regulated": "Regulated team password setup feedback"}, "id": "agent-span:abb9e634b7eaacc4297d27ef006b752de8caf3ec830e3a2b71618aa52021aee3", "kind": "research", "provenance": {"category": "entities", "end_line": 4, "entity_type": "observation", "epistemic_status": "agent_proposed", "item_effective_at": null, "item_id": "demo-regulated", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "april.md", "review_status": "accepted", "sha256": "1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50", "snapshot": "# April onboarding interviews\nEffective: 2026-04-09\nSolo teams reported that password setup blocked onboarding.\nRegulated teams reported that password setup helped them confirm workspace access.\n", "source_effective_at": "2026-04-09", "source_recorded_at": null, "start_line": 4}, "synthetic": true, "text": "Regulated teams reported that password setup helped them confirm workspace access.", "title": "April onboarding interviews"}');
INSERT INTO "versions" VALUES('394cdd2c520e3937293edf8f66130656ccb807b989ddf2f57b433aec6080c3f7','agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd','2026-12-26T17:48:51.790335+00:00','{"date": "2026-03-12", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-march": "March login decision"}, "id": "agent-span:626b247f5377b3d66f66336d7f2b259b6d292dc34815da1d7f7e08815b0730fd", "kind": "decision", "provenance": {"category": "claims", "end_line": 3, "entity_type": "decision", "epistemic_status": "source_reported", "item_effective_at": null, "item_id": "demo-claim-march", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "march.md", "review_status": "accepted", "sha256": "d01223954f52430098fc4dacf5cc32f834a9e214e2fefa2670c971c164477a36", "snapshot": "# March onboarding decision\nEffective: 2026-03-12\nThe March login decision deferred a social login pilot to prioritize invitation setup.\n", "source_effective_at": "2026-03-12", "source_recorded_at": null, "start_line": 3, "statement": "The March login decision deferred a social login pilot to prioritize invitation setup."}, "synthetic": true, "text": "The March login decision deferred a social login pilot to prioritize invitation setup.", "title": "March onboarding decision"}');
INSERT INTO "versions" VALUES('9930677be0986ea58b2bea54faa57710782612a82ed3ebe1dfb04fb583975f90','agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d','2026-12-26T17:48:51.790364+00:00','{"date": "2026-04-09", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-solo": "Solo team password setup feedback"}, "id": "agent-span:88ede56f85d594f3ebf8327ddb6425f6d653d361deb5f9bb5599d39ecac3d11d", "kind": "research", "provenance": {"category": "claims", "end_line": 3, "entity_type": "observation", "epistemic_status": "source_reported", "item_effective_at": null, "item_id": "demo-claim-april", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "april.md", "review_status": "accepted", "sha256": "1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50", "snapshot": "# April onboarding interviews\nEffective: 2026-04-09\nSolo teams reported that password setup blocked onboarding.\nRegulated teams reported that password setup helped them confirm workspace access.\n", "source_effective_at": "2026-04-09", "source_recorded_at": null, "start_line": 3, "statement": "Solo teams reported that password setup blocked onboarding."}, "synthetic": true, "text": "Solo teams reported that password setup blocked onboarding.", "title": "April onboarding interviews"}');
INSERT INTO "versions" VALUES('5cb3debb30ae2b0e8c9359c4110ea49acf4cd32329e171f6dfa04afb01b64994','agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1','2026-12-26T17:48:51.790394+00:00','{"date": "2026-06-16", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-june": "June login decision"}, "id": "agent-span:bead7d6147a4444f4fdabe44fa7b5ad736d50522bbe1f5f1b593f12581bee1e1", "kind": "decision", "provenance": {"category": "claims", "end_line": 3, "entity_type": "decision", "epistemic_status": "source_reported", "item_effective_at": null, "item_id": "demo-claim-june", "item_recorded_at": null, "product_id": "fictional-workspace", "relative_path": "june.md", "review_status": "accepted", "sha256": "3f43573ea476c5c99dbe4a826fc9cc832b6f3aab06b05ed162b66e588c81f50d", "snapshot": "# June onboarding decision\nEffective: 2026-06-16\nThe June login decision approved a limited social login pilot and superseded the March deferral.\n", "source_effective_at": "2026-06-16", "source_recorded_at": null, "start_line": 3, "statement": "The June login decision approved a limited social login pilot and superseded the March deferral."}, "synthetic": true, "text": "The June login decision approved a limited social login pilot and superseded the March deferral.", "title": "June onboarding decision"}');
INSERT INTO "versions" VALUES('ea56c977ce6b26be43ec26b2be8bfefbcd32b87b21bb56cf378c06f433516d51','agent-span:612b81916e4a9db0040ec1aa56084f2daa5044e5b801508343a721282d8773f9','2026-12-26T17:48:51.790424+00:00','{"date": "2026-04-09", "edges": [], "entities": {"fictional-workspace:7da7e1181e68:demo-login": "Social login", "fictional-workspace:7da7e1181e68:demo-solo": "Solo team password setup feedback"}, "id": "agent-span:612b81916e4a9db0040ec1aa56084f2daa5044e5b801508343a721282d8773f9", "kind": "research", "provenance": {"category": "relations", "end_line": 3, "epistemic_status": "inferred", "item_effective_at": null, "item_id": "demo-support", "item_recorded_at": null, "product_id": "fictional-workspace", "relation": {"from": "fictional-workspace:7da7e1181e68:demo-solo", "to": "fictional-workspace:7da7e1181e68:demo-login", "type": "RELATES_TO"}, "relative_path": "april.md", "review_status": "accepted", "sha256": "1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50", "snapshot": "# April onboarding interviews\nEffective: 2026-04-09\nSolo teams reported that password setup blocked onboarding.\nRegulated teams reported that password setup helped them confirm workspace access.\n", "source_effective_at": "2026-04-09", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "Solo teams reported that password setup blocked onboarding.", "title": "April onboarding interviews"}');
INSERT INTO "versions" VALUES('6385faceec21786187c90f642a5dbc840778bc34fff3fd583f5992dfada251d3','agent-span:07bf3abff7b4defd2a8484a3eefc8ab37df2a8312e552b498501cd7083239640','2026-12-26T17:48:51.790569+00:00','{"date": "2026-04-09", "edges": [{"from": "fictional-workspace:7da7e1181e68:demo-solo", "to": "fictional-workspace:7da7e1181e68:demo-regulated", "type": "CONTRADICTS"}], "entities": {"fictional-workspace:7da7e1181e68:demo-regulated": "Regulated team password setup feedback", "fictional-workspace:7da7e1181e68:demo-solo": "Solo team password setup feedback"}, "id": "agent-span:07bf3abff7b4defd2a8484a3eefc8ab37df2a8312e552b498501cd7083239640", "kind": "research", "provenance": {"category": "relations", "end_line": 3, "epistemic_status": "source_explicit", "item_effective_at": null, "item_id": "demo-conflict", "item_recorded_at": null, "product_id": "fictional-workspace", "relation": {"from": "fictional-workspace:7da7e1181e68:demo-solo", "to": "fictional-workspace:7da7e1181e68:demo-regulated", "type": "CONTRADICTS"}, "relative_path": "april.md", "review_status": "accepted", "sha256": "1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50", "snapshot": "# April onboarding interviews\nEffective: 2026-04-09\nSolo teams reported that password setup blocked onboarding.\nRegulated teams reported that password setup helped them confirm workspace access.\n", "source_effective_at": "2026-04-09", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "Solo teams reported that password setup blocked onboarding.", "title": "April onboarding interviews"}');
INSERT INTO "versions" VALUES('210c7cce8ccd55b079866c12221baa5006af3d6b6c26a14cd79a10f563b69b78','agent-span:d9b0b93554af0ef5f3fddc0e3f42d13d9bbc28f0dfb5db9aff070df32491c88e','2026-12-26T17:48:51.790620+00:00','{"date": "2026-04-09", "edges": [{"from": "fictional-workspace:7da7e1181e68:demo-solo", "to": "fictional-workspace:7da7e1181e68:demo-regulated", "type": "CONTRADICTS"}], "entities": {"fictional-workspace:7da7e1181e68:demo-regulated": "Regulated team password setup feedback", "fictional-workspace:7da7e1181e68:demo-solo": "Solo team password setup feedback"}, "id": "agent-span:d9b0b93554af0ef5f3fddc0e3f42d13d9bbc28f0dfb5db9aff070df32491c88e", "kind": "research", "provenance": {"category": "relations", "end_line": 4, "epistemic_status": "source_explicit", "item_effective_at": null, "item_id": "demo-conflict", "item_recorded_at": null, "product_id": "fictional-workspace", "relation": {"from": "fictional-workspace:7da7e1181e68:demo-solo", "to": "fictional-workspace:7da7e1181e68:demo-regulated", "type": "CONTRADICTS"}, "relative_path": "april.md", "review_status": "accepted", "sha256": "1f7f8f6f75d79d5a60453fd9aad4ba6536f3f645c141598567e4f87ef1eccc50", "snapshot": "# April onboarding interviews\nEffective: 2026-04-09\nSolo teams reported that password setup blocked onboarding.\nRegulated teams reported that password setup helped them confirm workspace access.\n", "source_effective_at": "2026-04-09", "source_recorded_at": null, "start_line": 4}, "synthetic": true, "text": "Regulated teams reported that password setup helped them confirm workspace access.", "title": "April onboarding interviews"}');
INSERT INTO "versions" VALUES('c19aa2bac669cc436023ccbf98e602359cdaf110a97c4c7100a064d93eb79ed1','agent-span:f717322084f29082562a432fdc1ec256e1fd165d83181608568ec332d8db5ebb','2026-12-26T17:48:51.790660+00:00','{"date": "2026-06-16", "edges": [{"from": "fictional-workspace:7da7e1181e68:demo-june", "to": "fictional-workspace:7da7e1181e68:demo-march", "type": "SUPERSEDES"}], "entities": {"fictional-workspace:7da7e1181e68:demo-june": "June login decision", "fictional-workspace:7da7e1181e68:demo-march": "March login decision"}, "id": "agent-span:f717322084f29082562a432fdc1ec256e1fd165d83181608568ec332d8db5ebb", "kind": "decision", "provenance": {"category": "relations", "end_line": 3, "epistemic_status": "source_explicit", "item_effective_at": "2026-06-16", "item_id": "demo-reversal", "item_recorded_at": null, "product_id": "fictional-workspace", "relation": {"from": "fictional-workspace:7da7e1181e68:demo-june", "to": "fictional-workspace:7da7e1181e68:demo-march", "type": "SUPERSEDES"}, "relative_path": "june.md", "review_status": "accepted", "sha256": "3f43573ea476c5c99dbe4a826fc9cc832b6f3aab06b05ed162b66e588c81f50d", "snapshot": "# June onboarding decision\nEffective: 2026-06-16\nThe June login decision approved a limited social login pilot and superseded the March deferral.\n", "source_effective_at": "2026-06-16", "source_recorded_at": null, "start_line": 3}, "synthetic": true, "text": "The June login decision approved a limited social login pilot and superseded the March deferral.", "title": "June onboarding decision"}');
CREATE INDEX source_history ON versions(source_id, recorded_at);
CREATE INDEX knowledge_passages_version ON knowledge_passages(product_id, version_id);
CREATE INDEX knowledge_revisions_legacy ON knowledge_revisions(legacy_version_id);
CREATE INDEX knowledge_revision_by_evidence ON knowledge_revision_evidence(product_id, evidence_id);
CREATE TRIGGER knowledge_dirty_versions_insert AFTER INSERT ON versions
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
CREATE TRIGGER knowledge_dirty_versions_update AFTER UPDATE ON versions
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
CREATE TRIGGER knowledge_dirty_versions_delete AFTER DELETE ON versions
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
CREATE TRIGGER knowledge_dirty_graph_proposal_jobs_insert AFTER INSERT ON graph_proposal_jobs
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
CREATE TRIGGER knowledge_dirty_graph_proposal_jobs_update AFTER UPDATE ON graph_proposal_jobs
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
CREATE TRIGGER knowledge_dirty_graph_proposal_jobs_delete AFTER DELETE ON graph_proposal_jobs
BEGIN
    UPDATE knowledge_projection SET generation = generation + 1 WHERE singleton = 1;
END;
CREATE TRIGGER native_preserve_version BEFORE DELETE ON versions
WHEN EXISTS (SELECT 1 FROM native_legacy_dependencies WHERE version_id = OLD.version_id)
BEGIN
    SELECT RAISE(ABORT, 'Version is required by accepted native knowledge');
END;
CREATE TRIGGER native_preserve_version_update BEFORE UPDATE ON versions
WHEN EXISTS (SELECT 1 FROM native_legacy_dependencies WHERE version_id = OLD.version_id)
BEGIN
    SELECT RAISE(ABORT, 'Version is required by accepted native knowledge');
END;
CREATE TRIGGER native_receipt_no_replace BEFORE INSERT ON native_proposal_receipts
WHEN EXISTS (SELECT 1 FROM native_proposal_receipts WHERE proposal_id = NEW.proposal_id)
BEGIN
    SELECT RAISE(ABORT, 'Native receipt is immutable');
END;
CREATE TRIGGER native_receipt_separate BEFORE INSERT ON graph_proposal_jobs
WHEN EXISTS (SELECT 1 FROM native_proposal_receipts WHERE proposal_id = NEW.proposal_id)
BEGIN
    SELECT RAISE(ABORT, 'Proposal identity belongs to an accepted native review');
END;
CREATE TRIGGER native_receipt_no_update BEFORE UPDATE ON native_proposal_receipts
BEGIN
    SELECT RAISE(ABORT, 'Native receipt is immutable');
END;
CREATE TRIGGER native_receipt_no_delete BEFORE DELETE ON native_proposal_receipts
BEGIN
    SELECT RAISE(ABORT, 'Native receipt is immutable');
END;
COMMIT;
