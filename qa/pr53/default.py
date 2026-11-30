import sys; sys.path.insert(0, ".")
from arh import admin as ad
import os
assert os.statvfs("/").f_flag & os.ST_RDONLY
print("default interpreter's library, real root ids:", ad._stdlib_bad("/usr/lib/python%d.%d" % sys.version_info[:2], 0))
