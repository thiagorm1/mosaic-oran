import math
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fit import score, TARGETS, COUNTS


def test_joint_score_is_zero_only_at_target_and_uses_all_six_metrics():
    target=TARGETS['disabled']
    value,terms=score(target)
    assert value==0 and len(terms)==6
    for metric in target:
        changed=target|{metric:target[metric]*2}
        assert score(changed)[0]>0


def test_screening_count_exposure_does_not_scale_load_or_satisfaction():
    target=TARGETS['disabled']
    short={k:v*450/850 if k in COUNTS else v for k,v in target.items()}
    value,_=score(short,duration=600,warmup=150)
    assert value<1e-25


def test_zero_handover_case_does_not_win_on_other_indicators():
    target=TARGETS['disabled']
    value,terms=score(target|{'handovers':0,'ping_pong_handovers':0})
    assert math.isfinite(value) and value>10
    assert terms['handovers']>50


def test_missing_satisfaction_is_not_silently_dropped():
    value,_=score(TARGETS['disabled']|{'user_satisfaction':None})
    assert math.isinf(value)
