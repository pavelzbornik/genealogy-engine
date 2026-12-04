"""Czech and Central-European archive adapters (ARON, SOA, AHMP, Porta Fontium, Kramerius, ANNO, ČÚZK)."""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_COMMON = os.path.join(os.path.dirname(_HERE), "common")
_ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (_HERE, _COMMON, _ENGINE_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
