import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from monitor import LiveCSV,Monitor


def test_live_csv_defers_partial_rows_and_never_recounts_consumed_rows(tmp_path):
    file=tmp_path/'kpis.csv';file.write_text('time,value\n1,2\n2,')
    reader=LiveCSV(file)
    assert reader.poll()[0]==[{'time':'1','value':'2'}]
    assert reader.poll()[0]==[]
    with file.open('a') as stream:stream.write('3\n')
    assert reader.poll()[0]==[{'time':'2','value':'3'}]
    assert reader.poll()[0]==[]
    file.write_text('time,value\n')
    rows,reset=reader.poll();assert reset and rows==[]


def test_live_csv_recognizes_atomic_file_replacement(tmp_path):
    file=tmp_path/'events.csv';file.write_text('time,event\n1,handover\n')
    reader=LiveCSV(file);assert len(reader.poll()[0])==1
    replacement=tmp_path/'replacement';replacement.write_text('time,event\n2,call_blockage\n')
    replacement.replace(file)
    rows,reset=reader.poll()
    assert reset and rows==[{'time':'2','event':'call_blockage'}]


def test_monitor_filters_warmup_and_only_reads_producer_files(tmp_path):
    status={'status':'running','total_rounds':500,'completed_rounds':0,'completed_simulations':0,
            'total_simulations':1500,'current_round':1,'current_mode':'disabled','current_seed':10000,
            'current_attempt':1,'started_at':'2026-11-27T00:00:00+00:00'}
    (tmp_path/'progress.json').write_text(json.dumps(status))
    round_folder=tmp_path/'round-0001';round_folder.mkdir()
    (round_folder/'config.json').write_text(json.dumps({'duration_s':100,'warmup_s':20}))
    attempt=round_folder/'disabled/attempt-01';attempt.mkdir(parents=True)
    events=attempt/'events.csv'
    events.write_text('time,event\n19,handover\n20,handover\n22,handover\n22,ping_pong_handover\n23,radio_link_failure')
    (attempt/'kpis.csv').write_text('time,base_station_load,user_satisfaction,active_users,offered_users\n25,.8,.9,3,4\n')
    (attempt/'run.log').write_text('[CMF-E2] Snapshot time_us=30000000 final=0\n')
    original={str(f):f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}
    monitor=Monitor(tmp_path);lines,_=monitor.snapshot()
    assert monitor.counts['handover']==2
    assert monitor.counts['ping_pong_handover']==1
    assert monitor.counts['radio_link_failure']==0
    assert any('30.0/100' in line for line in lines)
    monitor.snapshot();assert monitor.counts['handover']==2
    assert all(Path(name).read_bytes()==content for name,content in original.items())
    with events.open('a') as stream:stream.write('\n')
    monitor.snapshot();assert monitor.counts['radio_link_failure']==1
