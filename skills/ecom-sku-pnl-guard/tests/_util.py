"""测试共用：把 scripts/ 加进 sys.path，并在临时目录里跑一遍核算/诊断。"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL, "scripts")
EXAMPLES = os.path.join(SKILL, "examples")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

_CACHE = {}


def run_pipeline():
    """跑一次 核算 → 诊断，返回 (pnl, diagnosis) 两个信封；同一进程内只跑一次。"""
    if "result" in _CACHE:
        return _CACHE["result"]
    import sku_pnl
    out = tempfile.mkdtemp(prefix="pnl_guard_test_")
    pnl_path = os.path.join(out, "pnl.json")
    sku_pnl.main(["--data-dir", EXAMPLES, "--out-json", pnl_path])
    with open(pnl_path, encoding="utf-8") as handle:
        pnl = json.load(handle)
    diagnosis = None
    try:
        import diagnose
    except ImportError:
        diagnose = None
    if diagnose is not None:
        diag_path = os.path.join(out, "diagnosis.json")
        diagnose.main([pnl_path, "--thresholds", os.path.join(EXAMPLES, "thresholds.csv"),
                       "--fba-tiers", os.path.join(EXAMPLES, "fba_size_tiers.csv"), "--out-json", diag_path])
        with open(diag_path, encoding="utf-8") as handle:
            diagnosis = json.load(handle)
    _CACHE["result"] = (pnl, diagnosis, out)
    return _CACHE["result"]
