"""Own and supervise the real FlexRIC/E2/xApp processes for one experiment mode."""
from collections import Counter
import csv
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time

from e2.install import install, install_e2sim

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
FLEXRIC=ROOT/"flexric"


def build_flexric(output, execute):
    install(FLEXRIC)
    e2sim=ROOT/"ns-O-RAN-flexric/e2sim-kpmv3/e2sim"
    install_e2sim(e2sim)
    execute(["cmake","--build",e2sim/"build","--target","e2sim_static","-j4"],log=output/"e2sim-build.log")
    execute(["cmake","--install",e2sim/"build"],log=output/"e2sim-install.log")
    execute(["cmake","-S",FLEXRIC,"-B",FLEXRIC/"build",
             f"-DORANGE_CMF_SOURCE_DIR={HERE/'e2'}","-DNUM_THREADS_RIC=1"],
            log=output/"flexric-configure.log")
    execute(["cmake","--build",FLEXRIC/"build","--target","nearRT-RIC","xapp_cmf","-j4"],
            log=output/"flexric-build.log")


def _stop(process):
    if process.poll() is None:
        os.killpg(process.pid,signal.SIGINT)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid,signal.SIGKILL)
            process.wait()


def _wait_log(process,log,marker,timeout=15):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if marker in log.read_text(errors="replace"):
            return
        if process.poll() is not None:
            raise RuntimeError(f"Process exited {process.returncode}; log: {log}\n{log.read_text(errors='replace')[-4000:]}")
        time.sleep(.05)
    raise RuntimeError(f"Startup timeout; log: {log}")


def run_e2(binary,config,mode,output,environment,timeout,*,runtime=None):
    runtime=runtime or {}
    # Never stop unrelated RICs. Fail before launching if the lab ports are occupied.
    reservations=[]
    try:
        for port in (36421,36422):
            sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_SCTP)
            sock.bind(("127.0.0.1",port));reservations.append(sock)
    finally:
        for sock in reservations:sock.close()
    processes={};streams=[]
    started=time.monotonic()
    def launch(name,command,env):
        log=output/("run.log" if name=="node" else f"{name}.log")
        stream=log.open("w");streams.append(stream)
        process=subprocess.Popen(["stdbuf","-oL","-eL",*map(str,command)],env=env,cwd=ROOT,
                                 stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        processes[name]=process
        return process,log
    try:
        env=environment()|{"ORANGE_CMF_LOW_LATENCY":"1","ORANGE_CMF_KEEP_E2_NODE":"1"}
        env.pop("ORANGE_CMF_EMIT_CHANGES_ONLY",None)
        if json.loads(Path(config).read_text()).get("control_emit_changes_only",False):
            env["ORANGE_CMF_EMIT_CHANGES_ONLY"]="1"
        ric_env=env|{"ORANGE_CMF_MODE":mode,"ORANGE_CMF_AUDIT":str(output/"commands.csv")}
        args=["-c",Path(runtime.get("config",ROOT/".local/etc/flexric/flexric.conf")),
              "-p",str(runtime.get("plugins",ROOT/".local/lib/flexric"))+"/"]
        ric_command=[Path(runtime.get("ric",FLEXRIC/"build/examples/ric/nearRT-RIC")),*args]
        if env.get("ORANGE_CMF_DEBUG_RIC"):
            ric_command=["gdb","--batch","-ex","run","-ex","thread apply all bt","--args",*ric_command]
        ric,ric_log=launch("ric",ric_command,ric_env)
        _wait_log(ric,ric_log,"Initializing Task Manager")
        node,node_log=launch("node",[binary,f"--config={config}",f"--mode={mode}",f"--output={output}"],env)
        _wait_log(node,node_log,"[CMF-E2] Endpoint started")
        xapp=Path(runtime.get("xapp",FLEXRIC/"build/examples/xApp/c/orange/xapp_cmf"))
        for role in ("MRO","MLB"):
            command=[xapp,*args]
            if env.get("ORANGE_CMF_DEBUG_XAPP"):
                command=["gdb","--batch","-ex","run","-ex","thread apply all bt","--args",*command]
            launch(role.lower(),command,env|{"ORANGE_CMF_ROLE":role,
                   "ORANGE_CMF_SENT":str(output/f"sent-commands-{role.lower()}.csv")})
        node.wait(timeout=timeout)
        if node.returncode:
            raise RuntimeError(f"E2 node exited {node.returncode}; {node_log}\n{node_log.read_text(errors='replace')[-5000:]}")
        for role in ("mro","mlb"):
            processes[role].wait(timeout=15)
            if processes[role].returncode:
                raise RuntimeError(f"{role} xApp failed; log: {output/(role+'.log')}")
        if ric.poll() is not None:
            raise RuntimeError(f"RIC stopped unexpectedly; log: {ric_log}")
    finally:
        for process in reversed(list(processes.values())):_stop(process)
        for stream in streams:stream.close()
        (output/"processes.json").write_text(json.dumps({
            "wall_seconds":time.monotonic()-started,
            "processes":{name:{"pid":p.pid,"returncode":p.returncode} for name,p in processes.items()}
        },indent=2)+"\n")
    if processes["ric"].returncode!=0:
        raise RuntimeError(f"RIC did not stop cleanly: {processes['ric'].returncode}")
    validation=validate_transport(output)
    (output/"transport-validation.json").write_text(json.dumps(validation,indent=2)+"\n")


def validate_transport(output):
    def rows(file):
        with (output/file).open() as stream:return list(csv.DictReader(stream))
    def identity(row):
        scale=1e6 if row["parameter"]=="TTT" else 1e3
        return (round(float(row["time"])*1e6),row["source"],int(row["cell"]),row["parameter"],
                round(float(row["value"])*scale),round(float(row["lease_s"])*1e6))
    sent=rows("sent-commands-mro.csv")+rows("sent-commands-mlb.csv")
    gate=rows("commands.csv")
    applied=rows("applied-commands.csv")
    accepted=[row for row in gate if row["accepted"]=="1"]
    if Counter(map(identity,sent))!=Counter(map(identity,gate)):
        raise ValueError("E2 transport audit mismatch: xApp submissions differ from RIC decisions")
    if Counter(map(identity,accepted))!=Counter(map(identity,applied)):
        raise ValueError("E2 transport audit mismatch: accepted controls differ from applied controls")
    roles={role:{row["xapp_id"] for row in gate if row["source"]==role} for role in ("MRO","MLB")}
    if any(len(ids)!=1 for ids in roles.values()) or roles["MRO"]==roles["MLB"]:
        raise ValueError("Expected two distinct FlexRIC xApp identities")
    return {"external_flexric":True,"kpm_over_e2":True,"rc_over_e2":True,
            "cmf_before_e2_forwarding":True,"submitted":len(sent),"accepted":len(accepted),
            "rejected":len(gate)-len(accepted),"applied":len(applied),
            "all_submitted_commands_audited":True,"only_accepted_commands_applied":True,
            "xapp_ids":{role:next(iter(ids)) for role,ids in roles.items()}}
