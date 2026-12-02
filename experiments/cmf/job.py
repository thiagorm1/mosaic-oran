#!/usr/bin/env python3
"""Supervise a long calibration in its own process session, retaining its status."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time
from outputs import new_experiment

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task',choices=['fit','refit','polish'])
    parser.add_argument('--worker',type=Path)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--after-job',type=Path)
    args=parser.parse_args()
    if args.worker is None:
        folder=new_experiment(ROOT/'results','calibration-job',args.task)
        status={'task':args.task,'status':'starting','started_at':datetime.now(timezone.utc).isoformat()}
        (folder/'job.json').write_text(json.dumps(status,indent=2)+'\n')
        with (folder/'job.log').open('w') as log:
            command=[sys.executable,__file__,args.task,'--worker',str(folder)]
            if args.config:command+=['--config',str(args.config.resolve())]
            if args.after_job:command+=['--after-job',str(args.after_job.resolve())]
            child=subprocess.Popen(command,
                cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
        print(json.dumps({'pid':child.pid,'job':str(folder)},indent=2));return
    folder=args.worker
    status=json.loads((folder/'job.json').read_text())|{'status':'running','pid':os.getpid()}
    (folder/'job.json').write_text(json.dumps(status,indent=2)+'\n')
    sys.argv=[str(HERE/(args.task+'.py'))]
    if args.config:sys.argv+=['--config',str(args.config.resolve())]
    code=0
    try:
        if args.after_job:
            status['status']='waiting';status['after_job']=str(args.after_job)
            (folder/'job.json').write_text(json.dumps(status,indent=2)+'\n')
            while True:
                previous=json.loads((args.after_job/'job.json').read_text())
                if previous['status']=='complete':break
                if previous['status']=='failed':raise RuntimeError('Previous calibration job failed')
                time.sleep(5)
            status['status']='running'
            (folder/'job.json').write_text(json.dumps(status,indent=2)+'\n')
        runpy.run_path(sys.argv[0],run_name='__main__')
    except BaseException as error:
        import traceback
        traceback.print_exc();code=1
        status['error']=str(error)
    status|={'status':'complete' if code==0 else 'failed','returncode':code,
             'finished_at':datetime.now(timezone.utc).isoformat()}
    (folder/'job.json').write_text(json.dumps(status,indent=2)+'\n')
    raise SystemExit(code)

if __name__=='__main__':main()
