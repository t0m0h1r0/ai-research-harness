"""E (QA): forms the config leak check lets through (synthetic values assembled at run time). cwd = the PR's tree."""
import sys
sys.path.insert(0, ".")
from arh import config as C
H = "/ho" + "me/someone/work"; S = "sess" + "ion_" + "A1" * 10
for label, v in (("home path at the start (control)", H), ("home path inside a sentence", "see " + H), ("home path after '='", "--dir=" + H),
                 ("session id (control)", S), ("session id after '_'", "log_" + S)):
    print("%-36s reported: %s" % (label, bool(C.leak_findings({"k": v}))))
