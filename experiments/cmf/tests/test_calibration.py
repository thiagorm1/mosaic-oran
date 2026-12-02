import csv
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from calibrate import diagnostic_summary, VARIANTS


def save(path,columns,rows):
    with path.open('w',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(columns);writer.writerows(rows)


def test_diagnostics_excludes_warmup_and_checks_each_failure(tmp_path):
    fields=['coverage_fraction','connected_users','offered_users','connected_below_sensitivity',
            'connected_below_sinr','mean_best_rx_dbm','mean_raw_load','saturated_cells']
    save(tmp_path/'diagnostics.csv',['time',*fields],[[0,0,0,0,0,0,-90,0,0],[150,.25,10,20,1,0,-80,.2,0],
         [1000,.75,30,40,2,1,-70,.8,2],[1001,1,50,50,0,0,-60,1,3]])
    save(tmp_path/'radio-events.csv',['time','event','cause'],[[0,'radio_link_failure','coverage'],
         [150,'radio_link_failure','sinr'],[1000,'call_blockage','no_capacity']])
    save(tmp_path/'events.csv',['time','event'],[[0,'radio_link_failure'],[150,'radio_link_failure'],[1000,'call_blockage']])
    cfg={'warmup_s':150,'duration_s':1000}
    result=diagnostic_summary(tmp_path,cfg)
    assert result['sample_count']==2
    assert result['sample_means']['coverage_fraction']==.5
    assert result['sample_means']['connected_users']==20
    assert result['event_causes']=={'radio_link_failure:sinr':1,'call_blockage:no_capacity':1}
    save(tmp_path/'events.csv',['time','event'],[[150,'radio_link_failure']])
    with pytest.raises(ValueError,match='call_blockage'):
        diagnostic_summary(tmp_path,cfg)


def test_sensitivity_changes_one_unpublished_assumption_at_a_time():
    published={'tx_power_dbm','users','frequency_hz','bandwidth_hz','receiver_sensitivity_dbm',
               'inter_site_distance_m','bs_height_m','profile_rates_bps','profile_probabilities'}
    assert VARIANTS['baseline-los']=={}
    for name,changes in VARIANTS.items():
        assert len(changes)<=1
        assert not set(changes)&published
