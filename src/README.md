# Research workspace

This folder holds the working notes and throwaway helper scripts used while building the
registry. Nothing here is imported by the `phonehome` package, the site build, the tests or
CI, and you do not need any of it to use or contribute to the project.

| File | What it is |
| --- | --- |
| `STATUS.md` | running log of research passes: apps added, candidates skipped and why |
| `notes-batch.txt`, `ghs*.txt` | raw evidence captured from source files and GitHub code search |
| `probe.py`, `batch.sh` | fetch a URL with `curl` and print lines matching telemetry keywords (`batch.sh` reads `URL\|\|\|pattern` lines from stdin) |
| `ghs.py` | GitHub code search helper; needs an authenticated `gh` CLI and is rate-limited |
| `localgrep.py` | shallow-clones repositories and greps them for phone-home indicators |

The authoritative data is `data/apps/*.yaml`; each entry cites its own sources. Quoted
snippets in the notes come from third-party repositories and are kept only as research
evidence.
