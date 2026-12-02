import csv
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from e2_runner import validate_transport


def save(path,columns,rows):
    with path.open("w",newline="") as stream:
        writer=csv.writer(stream);writer.writerow(columns);writer.writerows(rows)


@pytest.fixture
def audit(tmp_path):
    columns=["time","source","cell","parameter","value","lease_s"]
    mro=[0,"MRO",1,"TTT",.128,1.1]
    mlb=[0,"MLB",1,"CIO",2,1.1]
    save(tmp_path/"sent-commands-mro.csv",columns,[mro])
    save(tmp_path/"sent-commands-mlb.csv",columns,[mlb])
    save(tmp_path/"commands.csv",columns+["accepted","xapp_id"],[mro+[1,7],mlb+[0,8]])
    save(tmp_path/"applied-commands.csv",columns,[mro])
    return tmp_path,columns,mro,mlb


def test_real_transport_audit_accounts_for_rejected_commands(audit):
    path,_,_,_=audit
    result=validate_transport(path)
    assert result["submitted"]==2
    assert result["accepted"]==result["applied"]==1
    assert result["rejected"]==1


def test_rejected_command_must_never_be_applied(audit):
    path,columns,mro,mlb=audit
    save(path/"applied-commands.csv",columns,[mro,mlb])
    with pytest.raises(ValueError,match="accepted controls differ"):
        validate_transport(path)


def test_every_submission_must_reach_the_ric_gate(audit):
    path,columns,mro,_=audit
    save(path/"commands.csv",columns+["accepted","xapp_id"],[mro+[1,7]])
    with pytest.raises(ValueError,match="submissions differ"):
        validate_transport(path)
