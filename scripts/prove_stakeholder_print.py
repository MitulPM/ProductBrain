"""Development proof only: print disposable QA/investor HTML with network denied."""
import argparse
from pathlib import Path
import sys

# Running as a script, not as an application export entry point.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.python.stakeholder_document import DIAGRAM, DIAGRAM_URI
from engine.python.stakeholder_document_fixture import rendered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for disposable samples")
    parser.add_argument("--html-only", action="store_true", help="skip optional local PDF printer")
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, exist_ok=False)
    attempts=[]
    def offline_fetch(url,*_args,**_kwargs):
        if url == DIAGRAM_URI:
            return {"string":DIAGRAM, "mime_type":"image/svg+xml"}
        attempts.append(url)
        raise ValueError("The print proof is offline.")
    for audience in ("qa","investor"):
        document=rendered(audience)
        for extension,body in (("html",document.html),("md",document.markdown)):
            with (args.output/f"{audience}.{extension}").open("xb") as file:
                file.write(body)
        if not args.html_only:
            from weasyprint import HTML
            target=args.output/f"{audience}.pdf"
            with target.open("xb") as file:
                HTML(string=document.html.decode("utf-8"),url_fetcher=offline_fetch).write_pdf(
                    file,pdf_variant="pdf/ua-1",custom_metadata=False)
    if attempts:
        raise RuntimeError("The local document tried to load an external resource.")
    print("QA and investor fixtures rendered with zero resource requests.")


if __name__ == "__main__":
    main()
