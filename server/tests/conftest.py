import os
import sys

# The build puts the compiled module here; see CMakeLists.txt.
sys.path.insert(0, os.environ["FINCH_ENGINE_PATH"])
