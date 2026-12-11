# Examples

One small folder for each kind of user. Each has a README, and each script runs as it is,
offline, on data it writes itself. Nothing here is project data.

To run them, add pyDIGGS to your environment (`uv add pydiggs`; the frames example needs
`uv add "pydiggs[frames]"`) and use `uv run python <script>` from the example's folder.
Python 3.11 or later.

| You are | Folder | The first task |
|---|---|---|
| An owner or agency that receives DIGGS files | [owner-acceptance](owner-acceptance/) | Check a delivered folder, accept or reject each file, and send back a findings report |
| A consulting firm or laboratory | [consultant-validate-convert](consultant-validate-convert/) | Validate before delivery, convert AGS4 to DIGGS and see every loss, compare two issues of a file |
| A software vendor | [vendor-embed](vendor-embed/) | Get findings as JSON from your own code, fail a build on findings, show DIGGS support |
| A geotechnical engineer or analyst | [engineer-dataframes](engineer-dataframes/) | Read a DIGGS file into pandas data frames |
| An AI agent, or a person setting one up | [ai-agent](ai-agent/) | Use the command line with JSON output, and connect the MCP server |

[browser-worker](browser-worker/) is not for a role: it shows pyDIGGS running in a web
page, with the file kept in the browser.

pyDIGGS validates, reads, writes, converts and compares DIGGS data. It does no
engineering calculation, so none of these examples does either.

The tests in `tests/test_examples.py` run every script, so an example that stops working
fails CI.
