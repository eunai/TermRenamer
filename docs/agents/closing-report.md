# Closing report

Read this guide before the last message of a piece of work.

At the end of every piece of work, in all three sizes ([Work sizes](agent-workflow.md#work-sizes)), the coordinator writes a closing report. It holds:

- one line with the SemVer impact (the bump level from the [versioning](versioning.md) rules, or "none, docs only") and whether it warrants a new version tag and release. A release is cut only when the user asks.
- the failed-run lines that "Check runs" in [agent-workflow.md](agent-workflow.md#check-runs) asks for: the check log's path and the failure lines of each intermittent failure and of each failure that remains, and each issue filed or updated for an intermittent failure.
- each interim policy set during the work ([Review loop](agent-workflow.md#review-loop)), with a link to its comment on the spec issue, or the words "no interim policy";
- a class for each **review miss**, a defect that a review did not find or a finding that came back in a later review, or the words "no review miss":
  - mechanical (a fixed pattern, a banned call, an import shape, a file location): "build a check", in the repo's own linter, hook or CI;
  - judgement (consistency across files, fit with the code around it): "add this exact line to `CODING_STANDARDS.md`", followed by the line.

  A mechanical miss always gets a check, never a line. On the user's yes to a line, a doc sub-agent adds it to the coding standards file ([Coding standards](agent-workflow.md#coding-standards)), and creates the file when it is missing.
