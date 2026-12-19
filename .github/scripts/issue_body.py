"""Turn recheck-report.md into an issue body that fits GitHub's 65,536-character limit.

Usage: python3 .github/scripts/issue_body.py recheck-report.md issue-body.md [run-url]

The body starts with a per-section count, then as much of the report as fits, cut at a
line boundary. The full report is uploaded as the `recheck-report` workflow artifact.
"""
import sys

LIMIT = 60000  # headroom below GitHub's 65,536-character maximum


def build(report, run_url="", limit=LIMIT):
    lines = report.splitlines()
    summary, section, n = [], None, 0
    for line in lines + ["## "]:
        if line.startswith("## "):
            if section:
                summary.append(f"- {section}: {n}")
            section, n = line[3:].strip(), 0
        elif line.startswith("- "):
            n += 1
    checked = [line for line in lines if line.startswith("Checked ")]
    if checked:
        summary += [""] + checked

    where = f"[this workflow run]({run_url})" if run_url else "this workflow run"
    head = [f"Full report: download the `recheck-report` artifact from {where}.", "", "**Summary**", ""]
    body = "\n".join(head + summary + ["", "---", ""]) + "\n"

    footer_room = 200
    kept, size = [], len(body)
    for line in lines:
        if size + len(line) + 1 > limit - footer_room:
            break
        kept.append(line)
        size += len(line) + 1
    body += "\n".join(kept)
    if len(kept) < len(lines):
        body += f"\n\n_Report truncated after {len(kept)} of {len(lines)} lines; the artifact has the rest._\n"
    return body


def main(argv):
    src, dst = argv[1], argv[2]
    run_url = argv[3] if len(argv) > 3 else ""
    try:
        report = open(src, encoding="utf-8").read()
    except FileNotFoundError:
        report = "The re-check did not produce a report; see the workflow log."
    body = build(report, run_url)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(body)
    print(f"{dst}: {len(body)} characters")


if __name__ == "__main__":
    main(sys.argv)
