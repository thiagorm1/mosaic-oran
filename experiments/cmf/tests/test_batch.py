import gzip
import json
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from batch import (METRICS,MODES,atomic,checked_result,compress_artifacts,repetition_config,
                   seeds,sha,summarize)


def test_500_distinct_paired_seeds():
    values=seeds(10000,500)
    assert len(set(values))==500 and values[-1]==2495011497
    for mode in MODES:
        assert repetition_config({'seed':2023},1,values[0])['seed']==10000
    with pytest.raises(ValueError):seeds(4294967295,2)


def test_checkpoint_rejects_changed_configuration_and_data(tmp_path):
    attempt=tmp_path/'attempt-01';attempt.mkdir();file=attempt/'events.csv';file.write_text('original')
    saved={'attempt':attempt.name,'config_sha256':'config','file_sha256':{'events.csv':sha(file)}}
    atomic(tmp_path/'result.json',saved)
    assert checked_result(tmp_path,'config')==saved
    with pytest.raises(ValueError,match='configuration'):checked_result(tmp_path,'other')
    file.write_text('changed')
    with pytest.raises(ValueError,match='data changed'):checked_result(tmp_path,'config')


def test_aggregate_uses_round_as_unit_and_preserves_paired_differences(tmp_path):
    rows=[]
    for i in (1,2):
        modes={m:{'metrics':{k:float(i)+(0.5 if m!='disabled' else 0) for k in METRICS}} for m in MODES}
        rows.append({'index':i,'seed':10000+i,'modes':modes})
    summarize(tmp_path,rows)
    summary=json.loads((tmp_path/'summary.json').read_text())
    assert summary['descriptive']['disabled']['handovers']['n']==2
    assert summary['descriptive']['disabled']['handovers']['mean']==1.5
    assert summary['paired_differences_vs_disabled']['prioritize_mro']['handovers']['mean_difference']==.5


def test_compression_preserves_logs_database_and_raw_csv(tmp_path):
    db=tmp_path/'db';db.mkdir()
    (tmp_path/'run.log').write_text('log payload')
    (db/'xapp_db').write_bytes(b'database payload')
    (tmp_path/'events.csv').write_text('raw csv')
    records=compress_artifacts(tmp_path)
    assert len(records)==2
    assert gzip.decompress((tmp_path/'run.log.gz').read_bytes())==b'log payload'
    assert gzip.decompress((db/'xapp_db.gz').read_bytes())==b'database payload'
    assert (tmp_path/'events.csv').read_text()=='raw csv'
    assert not (tmp_path/'run.log').exists()


def test_stream_keys_do_not_overlap_between_500_rounds_or_user_families():
    keys=set()
    for seed in seeds(10000,500):
        current={seed+prefix+u*step for prefix,step in ((1000003,17),(2000003,31),(3000017,47)) for u in range(380)}
        assert len(current)==380*3
        assert keys.isdisjoint(current)
        keys.update(current)
