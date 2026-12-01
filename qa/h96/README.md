# QA harness #96 (18dce77): progress marks
Copy the probes into the root of the PR tree (as _e_probe.py) and run them ONLY inside the isolation script
qa/pr63/sandbox2.sh (branch qa/20261130-pr63): read-only file system and recording fakes for the admin commands.
- probe_marks_fifo.py: marks written by deploy-admin dry-run; a FIFO without a reader blocks mark().
- probe_single_dryrun.py: the single entry's dry-run on an already deployed tree writes the admin stage marks.
