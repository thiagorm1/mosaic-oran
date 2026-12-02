import csv
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fit_validation import validate_recovery


def write(tmp_path,events):
    with (tmp_path/'events.csv').open('w') as f:
        writer=csv.writer(f);writer.writerow(['user','event'])
        writer.writerows([1,e] for e in events)


def test_recovery_requires_an_admitted_call_and_actual_failure(tmp_path):
    write(tmp_path,['call_attempt','call_admitted','handover','radio_link_failure',
                    'connection_recovered','handover','radio_link_failure','connection_recovered'])
    assert validate_recovery(tmp_path)['recoveries']==2


@pytest.mark.parametrize('events',[
    ['call_attempt','call_blockage','connection_recovered'],
    ['call_attempt','call_admitted','connection_recovered'],
    ['call_attempt','call_admitted','radio_link_failure','handover'],
    ['call_attempt','call_admitted','radio_link_failure','connection_recovered','connection_recovered'],
])
def test_invalid_transitions_are_rejected(tmp_path,events):
    write(tmp_path,events)
    with pytest.raises(ValueError):validate_recovery(tmp_path)
