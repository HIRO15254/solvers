"""One IMDSv2 Spot notice check, executed by the guest's systemd timer."""
import json
import os
from pathlib import Path
import signal
import subprocess
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT=Path('/mnt/large')
IMDS='http://169.254.169.254/latest/'


def terminating():
    http=build_opener(ProxyHandler({}))
    token=Request(IMDS+'api/token',method='PUT',headers={'X-aws-ec2-metadata-token-ttl-seconds':'30'})
    with http.open(token,timeout=2) as response:
        request=Request(IMDS+'meta-data/spot/instance-action',headers={'X-aws-ec2-metadata-token':response.read().decode()})
    try:
        with http.open(request,timeout=2) as response:
            return json.load(response)['action']=='terminate'
    except HTTPError as error:
        if error.code==404:return False
        raise


def save_on_notice(root,marker):
    state=json.loads((root/'worker.json').read_bytes())
    current=state['phase'],state['t']
    if state['state']!='running' or current<=(state.get('saved_phase',0),state.get('saved_t',0)):return
    pids=subprocess.run(['pgrep','-x','solvers'],capture_output=True,text=True).stdout.split()
    for pid in pids:
        try:
            fd=os.pidfd_open(int(pid))
        except ProcessLookupError:
            continue
        try:
            if Path('/proc',pid,'exe').resolve()!=root/'solvers':continue
            # Preserve the last complete file on EBS even if less than a full write remains.
            if marker.exists():return
            signal.pidfd_send_signal(fd,signal.SIGINT)
            marker.write_text(str(current))
            print('Spot termination notice: requested checkpoint',current,flush=True)
            return
        finally:
            os.close(fd)


if __name__=='__main__' and terminating() and (ROOT/'worker.json').exists():
    save_on_notice(ROOT,Path('/run/large-notice/sent'))
