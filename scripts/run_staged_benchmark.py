"""Run repeatable end-to-end Locust tests on Windows against YOUR Azure VM.

Run from the project directory using the existing .venv. Creates a new SSH
forward on local port 18001 and streams Linux resource samples. Does not
create resources, change NSG rules, or upload credentials. Requires the API
server to be running on the VM and the SSH host key to be trusted already.
"""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from datetime import datetime, timezone

# Executed by the remote VM's existing Python. Standard library only.
REMOTE = r'''
import csv, os, sys, time

def snapshot():
    cpus = {}
    with open('/proc/stat') as f:
        for line in f:
            parts = line.split()
            if not parts[0].startswith('cpu'): break
            n = list(map(int, parts[1:9]))
            cpus[parts[0]] = (sum(n), n[3]+n[4], n[7])
    mem = {}
    with open('/proc/meminfo') as f:
        for line in f:
            p=line.split(); mem[p[0].rstrip(':')]=int(p[1])
    rx=tx=0
    with open('/proc/net/dev') as f:
        for line in list(f)[2:]:
            iface, data = line.split(':',1)
            if iface.strip() == 'lo': continue
            v=data.split(); rx+=int(v[0]); tx+=int(v[8])
    app={}; ssh={}; app_rss=0
    for pid in os.listdir('/proc'):
        if not pid.isdigit(): continue
        try:
            with open('/proc/'+pid+'/stat') as f: raw=f.read()
            name=raw[raw.index('(')+1:raw.rindex(')')]
            fields=raw[raw.rindex(')')+2:].split()
            ticks=int(fields[11])+int(fields[12]); start=fields[19]
            rss=int(fields[21])*os.sysconf('SC_PAGE_SIZE')/1048576
            if name.startswith('sshd'): ssh[(pid,start)]=ticks
            with open('/proc/'+pid+'/cmdline','rb') as f: cmd=f.read().split(b'\0')
            if any(b'uvicorn' in arg for arg in cmd) and b'main:app' in cmd:
                app[(pid,start)]=ticks; app_rss+=rss
        except (OSError, ValueError, IndexError): pass
    return cpus,mem,rx,tx,app,ssh,app_rss

def cpu_pct(old,new):
    total=new[0]-old[0]
    return (100*(total-new[1]+old[1])/total, 100*(new[2]-old[2])/total) if total>0 else (0,0)

def proc_pct(old,new,dt):
    return 100*sum(max(0,ticks-old[k]) for k,ticks in new.items() if k in old)/os.sysconf('SC_CLK_TCK')/dt

writer=csv.writer(sys.stdout,lineterminator='\n')
writer.writerow(['epoch_utc','cpu_total_pct','cpu_max_core_pct','cpu_steal_pct','ram_available_mib','swap_used_mib','rx_mbps','tx_mbps','uvicorn_cpu_pct_one_core','uvicorn_rss_mib','uvicorn_process_count','sshd_cpu_pct_one_core']); sys.stdout.flush()
last=snapshot(); t=time.monotonic(); deadline=t+3600
while time.monotonic()<deadline:
    time.sleep(1); now=time.monotonic(); cur=snapshot(); dt=now-t
    cpu,steal=cpu_pct(last[0]['cpu'],cur[0]['cpu'])
    core=max((cpu_pct(last[0][k],v)[0] for k,v in cur[0].items() if k!='cpu' and k in last[0]),default=0)
    writer.writerow([round(time.time(),3),round(cpu,2),round(core,2),round(steal,2),round(cur[1]['MemAvailable']/1024,2),round((cur[1]['SwapTotal']-cur[1]['SwapFree'])/1024,2),round(max(0,cur[2]-last[2])*8/dt/1e6,3),round(max(0,cur[3]-last[3])*8/dt/1e6,3),round(proc_pct(last[4],cur[4],dt),2),round(cur[6],2),len(cur[4]),round(proc_pct(last[5],cur[5],dt),2)])
    sys.stdout.flush(); last=cur; t=now
'''


def parse_stats(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    row = next(r for r in rows if r['Name'] == 'Aggregated')
    count = int(row['Request Count'])
    failures = int(row['Failure Count'])
    if not count:
        raise ValueError('No completed requests in stats')
    return {'requests': count, 'failures': failures,
            'failure_pct': 100 * failures / count,
            'rps': float(row['Requests/s']),
            'p50_ms': float(row['50%']), 'p95_ms': float(row['95%']),
            'p99_ms': float(row['99%']), 'mean_ms': float(row['Average Response Time']),
            'max_ms': float(row['Max Response Time'])}


def stop_reason(stats, max_failure_pct, max_p95_ms):
    if stats['failure_pct'] >= max_failure_pct:
        return f"failure rate {stats['failure_pct']:.2f}% >= {max_failure_pct}%"
    if stats['p95_ms'] >= max_p95_ms:
        return f"p95 {stats['p95_ms']:.0f} ms >= {max_p95_ms} ms"
    return None


def probe(base, timeout=20):
    # No proxy: every request must go to the local, SSH-forwarded socket.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base + '/', timeout=timeout) as f:
        body = json.load(f)
    if body.get('status') != 'ok' or '/v2/anomalies' not in body.get('endpoints', []):
        raise RuntimeError('Unexpected API; start the correct V2 service on the VM.')
    for path in ('/anomalies', '/chart', '/v2/anomalies', '/v2/chart', '/v2/summary'):
        with opener.open(base + path, timeout=timeout) as f:
            f.read()


def warmup(base, ssh, telemetry):
    for i in range(25):
        if ssh.poll() is not None:
            raise RuntimeError('SSH exited. Check VM status, public IP, private key and port 22 rule.')
        try:
            probe(base)
            if telemetry.stat().st_size > 200:
                return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError('Could not reach correct API through SSH. Confirm Uvicorn is still running on port 8000.')


def proc_stats(p):
    try:
        return p.cpu_percent(), p.memory_info().rss / 1048576
    except Exception:  # process may have exited between poll and sampling
        return 0.0, 0.0


def run_stage(args, base, folder, version, users, repeat, ssh, psutil):
    label = f'{version}-{users}-r{repeat}'
    prefix = folder / label
    runtime = math.ceil(users / args.spawn_rate) + args.hold_seconds
    env = dict(os.environ, LOCUST_WAIT='0', DETECTOR_VERSION=version, NO_PROXY='127.0.0.1,localhost')
    cmd = [sys.executable, '-m', 'locust', '-f', 'locustfile.py', '--headless',
           '--only-summary', '--reset-stats', '-u', str(users), '-r', str(args.spawn_rate),
           '-t', f'{runtime}s', '--host', base, '--csv', str(prefix),
           '--stop-timeout', '5', '--exit-code-on-error', '0']
    print(f'\n{label}: {runtime}s including ramp, then {args.cooldown}s cooldown.', flush=True)
    started = time.time()
    with (folder / f'{label}.log').open('wb') as log, (folder / f'{label}_client.csv').open('w', newline='', encoding='utf-8') as client:
        w = csv.writer(client)
        w.writerow(['epoch_utc','cpu_total_pct','cpu_max_core_pct','ram_available_mib','rx_mbps','tx_mbps','locust_cpu_pct_one_core','locust_rss_mib','ssh_cpu_pct_one_core','ssh_rss_mib'])
        job = subprocess.Popen(cmd, cwd=args.project, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            lp=psutil.Process(job.pid); sp=psutil.Process(ssh.pid)
            psutil.cpu_percent(percpu=True); lp.cpu_percent(); sp.cpu_percent()
            last_net=psutil.net_io_counters(); prev=time.monotonic()
            while job.poll() is None:
                if ssh.poll() is not None: raise RuntimeError('SSH connection lost.')
                if time.time() - started > runtime + 40: raise RuntimeError('Locust exceeded expected run time.')
                time.sleep(1)
                now=time.monotonic(); net=psutil.net_io_counters(); dt=now-prev
                cores=psutil.cpu_percent(percpu=True); mem=psutil.virtual_memory()
                lc,lm=proc_stats(lp); sc,sm=proc_stats(sp)
                w.writerow([round(time.time(),3),round(sum(cores)/len(cores),2),round(max(cores),2),round(mem.available/1048576,2),round(max(0,net.bytes_recv-last_net.bytes_recv)*8/dt/1e6,3),round(max(0,net.bytes_sent-last_net.bytes_sent)*8/dt/1e6,3),round(lc,2),round(lm,2),round(sc,2),round(sm,2)])
                client.flush(); last_net=net; prev=now
        finally:
            if job.poll() is None:
                job.terminate()
                try: job.wait(timeout=10)
                except subprocess.TimeoutExpired: job.kill(); job.wait()
    ended=time.time()
    if job.returncode != 0:
        raise RuntimeError(f'{label} exited with status {job.returncode}. See local .log file.')
    result=parse_stats(folder / f'{label}_stats.csv')
    # Confirm user count actually reached target in Locust's stats history.
    with (folder / f'{label}_stats_history.csv').open(encoding='utf-8-sig',newline='') as f:
        reached=max((int(r['User Count']) for r in csv.DictReader(f)), default=0)
    result.update(label=label, version=version, users=users, repeat=repeat,
                  start_epoch_utc=started, end_epoch_utc=ended,
                  estimated_ramp_seconds=math.ceil(users/args.spawn_rate), max_users_seen=reached)
    if reached < users:
        result['stop_reason']=f'only {reached} of {users} users recorded'
    else:
        result['stop_reason']=stop_reason(result,args.max_failure_pct,args.max_p95_ms)
    print(f"{label}: {result['rps']:.2f} RPS | p95 {result['p95_ms']:.0f} ms | {result['failures']}/{result['requests']} failures | max users {reached}", flush=True)
    return result


def bundle(folder):
    dest=folder.with_suffix('.zip')
    with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.iterdir()):
            if path.suffix in ('.csv','.json'):
                z.write(path,arcname=path.name)
    return dest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vm',required=True,help='SSH target, azureuser@VM_PUBLIC_IP')
    p.add_argument('--key',type=Path,required=True,help='Existing private SSH key (never included in results)')
    p.add_argument('--project',type=Path,default=Path.cwd())
    p.add_argument('--stages',nargs='+',type=int,default=[20,50,100,200,500])
    p.add_argument('--repeats',type=int,default=2)
    p.add_argument('--spawn-rate',type=int,default=25)
    p.add_argument('--hold-seconds',type=int,default=45)
    p.add_argument('--cooldown',type=int,default=8)
    p.add_argument('--max-failure-pct',type=float,default=1.0)
    p.add_argument('--max-p95-ms',type=float,default=2000)
    p.add_argument('--port',type=int,default=18001)
    args=p.parse_args(); args.project=args.project.resolve(); args.key=args.key.expanduser().resolve()
    if (not args.key.is_file() or not (args.project/'locustfile.py').is_file() or not shutil.which('ssh')):
        p.error('Need existing SSH key, ssh executable, and project folder with locustfile.py.')
    if not all(1<=u<=500 for u in args.stages) or sorted(set(args.stages))!=args.stages or not (1<=args.repeats<=3 and 1<=args.spawn_rate<=50 and 15<=args.hold_seconds<=120 and 0<=args.cooldown<=30):
        p.error('Use increasing stages up to 500, 1–3 repeats, 1–50 spawn/s, 15–120s hold and 0–30s cooldown.')
    if not (0 < args.max_failure_pct <= 5 and 100 <= args.max_p95_ms <= 5000 and 1024<=args.port<=65535) or args.vm.startswith('-') or '@' not in args.vm or any(c.isspace() for c in args.vm):
        p.error('Invalid guardrail, port, or SSH host.')
    try:
        import psutil
        from importlib.metadata import version as pkg_version
        locust_version=pkg_version('locust')
    except Exception:
        p.error('Run with project .venv Python; it needs Locust and psutil.')
    folder=args.project/'benchmark'/('staged-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    folder.mkdir(parents=True,exist_ok=False)
    base=f'http://127.0.0.1:{args.port}'
    metadata={'started_utc':datetime.now(timezone.utc).isoformat(), 'locust_version':locust_version,
              'client_os':platform.system(), 'client_logical_cpus':psutil.cpu_count(),
              'client_ram_mib':round(psutil.virtual_memory().total/1048576,2),
              'stages':args.stages, 'repeats':args.repeats, 'spawn_rate':args.spawn_rate,
              'hold_seconds_after_estimated_ramp':args.hold_seconds, 'cooldown_seconds':args.cooldown,
              'max_failure_pct':args.max_failure_pct,'max_p95_ms':args.max_p95_ms,
              'mode':'cached API GETs; no think time; SSH local forward; same weighted Locust task mix; stats reset after spawn',
              'runs':[], 'skipped':[], 'status':'started'}
    def save(): (folder/'manifest.json').write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf-8')
    save(); telemetry=folder/'vm_telemetry.csv'; ssh=None; error=None
    try:
        with telemetry.open('wb') as fout:
            print('Opening a new SSH tunnel and VM telemetry stream...',flush=True)
            ssh=subprocess.Popen(['ssh','-i',str(args.key),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                                   '-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
                                   '-o','ConnectTimeout=12','-T','-L',f'127.0.0.1:{args.port}:127.0.0.1:8000',args.vm,
                                   'python3','-u','-'],stdin=subprocess.PIPE,stdout=fout)
            ssh.stdin.write(REMOTE.encode('utf-8')); ssh.stdin.close()
            warmup(base,ssh,telemetry)
            print('API and VM monitoring connected. Starting staged tests.',flush=True)
            blocked={}
            for users in args.stages:
                for repeat in range(1,args.repeats+1):
                    order=('v1','v2') if repeat%2 else ('v2','v1')
                    for version in order:
                        if version in blocked:
                            metadata['skipped'].append({'version':version,'users':users,'repeat':repeat,'reason':blocked[version]}); save(); continue
                        result=run_stage(args,base,folder,version,users,repeat,ssh,psutil)
                        metadata['runs'].append(result)
                        if result['stop_reason']:
                            blocked[version]=result['stop_reason']; print(f"Guardrail: no further runs for {version}: {blocked[version]}",flush=True)
                        save(); time.sleep(args.cooldown)
                if len(blocked)==2: break
            metadata['status']='complete_with_guardrails' if blocked else 'complete'
    except KeyboardInterrupt:
        error='Interrupted by user'; metadata['status']='interrupted'
    except Exception as exc:
        error=str(exc); metadata['status']='incomplete'
    finally:
        if ssh is not None and ssh.poll() is None:
            ssh.terminate()
            try: ssh.wait(timeout=5)
            except subprocess.TimeoutExpired: ssh.kill(); ssh.wait()
        metadata['ended_utc']=datetime.now(timezone.utc).isoformat()
        if error: metadata['error']=error
        save(); dest=bundle(folder)
        print(f'\nResults ZIP (upload to chat): {dest}',flush=True)
        if error: print(f'Incomplete: {error}',file=sys.stderr)
    return 1 if error else 0


if __name__=='__main__':
    sys.exit(main())
