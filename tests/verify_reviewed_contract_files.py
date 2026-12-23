"""Independent offline readers for an explicitly selected disposable test copy."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def wire(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode("utf-8")


def digest(value):
    return sha256(wire(value)).hexdigest()


def verify_reviewed_contract_files(markdown,json_path,csv_path,*,spreadsheet=False):
    # Parse the actual selected files with real GFM, JSON, and CSV readers.
    markdown_ast=json.loads(subprocess.run(["pandoc","-f","gfm","-t","json",str(markdown)],
                                          capture_output=True,check=True,timeout=15).stdout)
    blocks=[block for block in markdown_ast["blocks"] if block["t"]=="CodeBlock"]
    if len(blocks)!=1:raise ValueError("No unique typed Markdown contract.")
    engineering=json.loads(blocks[0]["c"][1])
    agent=json.loads(Path(json_path).read_bytes())
    for artifact in (engineering,agent):
        if (artifact["schema"]!="productbrain-reviewed-check-contract-v1"
                or artifact["digest"]!=digest({key:value for key,value in artifact.items() if key!="digest"})
                or artifact["scopeDigest"]!=digest({key:artifact[key] for key in ("scope","decision","typedReview","source","accepted")})
                or artifact["checksDigest"]!=digest(artifact["checks"])
                or artifact["transferAllowed"] is not False or artifact["executionAllowed"] is not False):
            raise ValueError("A real file did not preserve the exact reviewed contract.")
    if engineering["audience"]!="engineering" or agent["audience"]!="coding-agent" or engineering["format"]!="engineering-markdown" or agent["format"]!="coding-agent-json":
        raise ValueError("Wrong private contract audience.")
    common=("scope","decision","typedReview","source","accepted","checks","scopeDigest","checksDigest")
    if any(engineering[key]!=agent[key] for key in common):raise ValueError("Marked-up and JSON scope differ.")
    with Path(csv_path).open(encoding="utf-8",newline="") as stream:
        rows=list(csv.DictReader(stream))
    if len(rows)!=len(agent["checks"]):raise ValueError("Spreadsheet rows differ.")
    qa_body={**{key:value for key,value in agent.items() if key!="digest"},"audience":"qa","format":"qa-csv"}
    qa_digest=digest(qa_body)
    for row,expected in zip(rows,agent["checks"],strict=True):
        neutralized=set(json.loads(row["neutralizedColumns"]))
        def text(key):
            item=row[key]
            if key in neutralized:
                if not item.startswith("'"):raise ValueError("Formula neutralization missing.")
                item=item[1:]
            return item
        if (text("audience")!="qa" or text("format")!="qa-csv" or row["scopeDigest"]!=agent["scopeDigest"]
                or row["checksDigest"]!=agent["checksDigest"] or row["digest"]!=qa_digest
                or json.loads(row["transferAllowed"]) is not False or json.loads(row["executionAllowed"]) is not False
                or any(json.loads(row[k])!=agent[k] for k in
                     ("scope","decision","typedReview","source","accepted"))):
            raise ValueError("Spreadsheet contract binding differs.")
        for field in ("id","kind","wording","status"):
            if text(field)!=expected[field]:raise ValueError("Spreadsheet exact wording changed.")
        for field in ("expected","forbidden","protected"):
            if json.loads(row[field])!=expected[field]:raise ValueError("Spreadsheet typed check changed.")
        if expected["blockedReason"] is None:
            if json.loads(row["blockedReason"]) is not None:raise ValueError("Ready row became blocked.")
        elif text("blockedReason")!=expected["blockedReason"]:raise ValueError("Blocked reason changed.")
    check=next(item for item in agent["checks"] if item["id"]=="paid-seats")
    if check["expected"]!={"unit":"seats","operator":"eq","value":10} or check["forbidden"]!={"unit":"seats","operator":"ne","value":10}:
        raise ValueError("The independently reviewed ten-seat protection did not survive all formats.")
    if not any(row["status"]=="blocked" and row["protected"] for row in agent["checks"]):
        raise ValueError("Untyped protection was not explicitly blocked.")
    if spreadsheet:
        # This optional host-only proof is not a product dependency or native
        # renderer. Use a separate user profile and directory: no user's
        # existing spreadsheet settings or files are read or changed.
        import openpyxl
        tool=shutil.which("soffice")
        if not tool:raise ValueError("A real spreadsheet reader is unavailable.")
        with TemporaryDirectory(prefix="pb-check-reader-") as folder:
            target=Path(folder);profile=target/"profile"
            subprocess.run([tool,"--headless","-env:UserInstallation="+profile.as_uri(),
                "--infilter=Text - txt - csv (StarCalc):44,34,76,1","--convert-to","xlsx","--outdir",str(target),str(csv_path)],
                capture_output=True,check=True,timeout=45)
            workbook=openpyxl.load_workbook(target/(Path(csv_path).stem+".xlsx"),read_only=True,data_only=False)
            try:
                cells=list(workbook.active.iter_rows())
                if any(cell.data_type=="f" for row in cells for cell in row):raise ValueError("A reviewed string became a spreadsheet formula.")
                headings=[cell.value for cell in cells[0]]
                calc=[dict(zip(headings,[cell.value for cell in row])) for row in cells[1:]]
                if len(calc)!=len(rows):raise ValueError("Spreadsheet application dropped contract rows.")
                for row,expected in zip(calc,rows,strict=True):
                    if row["id"]!=expected["id"] or row["checksDigest"]!=agent["checksDigest"] or row["scopeDigest"]!=agent["scopeDigest"]:
                        raise ValueError("Spreadsheet application changed row or scope identity.")
                    for key in ("expected","forbidden"):
                        if json.loads(row[key])!=json.loads(expected[key]):raise ValueError("Spreadsheet application changed typed result.")
                    word=row["wording"];allowed={expected["wording"]}
                    if "wording" in json.loads(expected["neutralizedColumns"]):allowed.add(expected["wording"].removeprefix("'"))
                    if word not in allowed:raise ValueError("Spreadsheet application changed reviewed wording.")
            finally:workbook.close()
    return {"rows":len(rows),"scopeDigest":agent["scopeDigest"],"checksDigest":agent["checksDigest"],"spreadsheet":spreadsheet}
