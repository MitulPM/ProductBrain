#!/usr/bin/env python3
"""Offline, owner-invoked recovery into a NEW Linux directory; no promotion."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.python.workspace_recovery import create_backup, restore_backup, _hash, MANIFEST
from engine.python.workspace_lock import WorkspaceBusy, UnsafeWorkspace

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("action",choices=("backup","recover"))
parser.add_argument("source",type=Path,help="Exact absolute cold workspace or sealed backup")
parser.add_argument("destination",type=Path,help="New absolute path in an existing private folder")
parser.add_argument("--manifest-sha256",help="Previously retained backup fingerprint, required for recover")
args=parser.parse_args()
if (args.action=="recover") != (args.manifest_sha256 is not None):
    parser.error("Supply the previously retained fingerprint only for recover.")
try:
    if args.action=="backup":
        create_backup(args.source,args.destination)
        print("Backup manifest SHA-256:",_hash(args.destination/MANIFEST))
    else:
        restore_backup(args.source,args.destination,args.manifest_sha256)
        print("Recovered into a separate directory. Historical records are not current approval. No workspace was promoted.")
except (OSError,ValueError,WorkspaceBusy,UnsafeWorkspace) as error:
    parser.exit(1,"Recovery refused. Keep all original files; verify path, backup and workspace availability.\n")
