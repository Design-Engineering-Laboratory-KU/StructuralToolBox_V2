import os
import sys

# The core modules import each other by bare name (``import nd``), so this
# folder has to be on sys.path whichever of them is imported first.
_CLASSES_DIR = os.path.dirname(os.path.abspath(__file__))
if _CLASSES_DIR not in sys.path:
    sys.path.insert(0, _CLASSES_DIR)
