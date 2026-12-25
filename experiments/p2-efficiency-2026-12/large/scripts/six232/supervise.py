"""Run from the original worktree. Re-entry reconnects; never replace a live VM."""
import json
import subprocess
import time

import archive_run as archive
import host as h
from fleet import NoCapacity


def monitor(plan,vm):
    last=None
    errors=0
    while time.time()<plan['limit']:
        try:
            raw=h.remote(vm,'if test -f /mnt/large/worker.json; then cat /mnt/large/worker.json; else systemctl is-active large-worker || tail -12 prepare.log; fi')
            if not raw.startswith(b'{'):
                if raw.strip()!=b'active':raise RuntimeError('guest setup: '+raw.decode(errors='replace')[-600:])
                time.sleep(20);continue
            s=json.loads(raw)
            if s['state']=='running' and time.time()-h.dt.datetime.fromisoformat(s['utc']).timestamp()>600:
                h.remote(vm,'systemctl is-active large-worker')
            h.save(h.VAULT/'worker-last.json',s)
            if s.get('checkpoint'):
                h.save(h.VAULT/'last-save.json',dict(phase=s['saved_phase'],t=s['saved_t'],utc=s['checkpoint']))
            archive.sync(vm,s)
            key=(s['phase'],s['t']//25,s['state'],s.get('checkpoint'))
            if last!=key:
                print('LIVE',s['state'],s['phase'],s['t'],'checkpoint',s.get('saved_phase'),s.get('saved_t'),flush=True)
                last=key
            if s['state']=='done':
                archive.finish(vm,s['proof'])
                return True
            if s['state'] in ('error','paused'):
                raise ValueError('retaining disk: '+str(s.get('error',s.get('warning','paused'))))
            errors=0
        except (RuntimeError,subprocess.SubprocessError) as exc:
            state=h.instance(vm)['State']['Name']
            if state in ('shutting-down','terminated'):return False
            errors+=1
            print('SYNC ERROR',type(exc).__name__,str(exc)[:450],flush=True)
            if errors>=4:raise
        time.sleep(45)
    raise TimeoutError('hard deadline; disk retained')


def retire(plan,vm,verified):
    ec=h.regional(vm['zone'])
    h.wait_for('instance_terminated',vm)
    vm['ended']=time.time()
    if not verified:
        vm['interrupted']=True
        plan['phase']='ready'
        h.save(h.PLAN,plan)
        ec.get_waiter('volume_available').wait(VolumeIds=[plan['volume']],WaiterConfig=dict(Delay=5,MaxAttempts=60))
        print('INTERRUPTED: restoring from retained disk',flush=True)
        return
    plan['phase']='verified'
    h.save(h.PLAN,plan)
    proof=h.load(h.VAULT/'local-verified.json')
    if proof!=h.load(h.VAULT/'verified.json') or proof['resume']!=8000:raise ValueError('verification gate')
    dest=h.VAULT/'part7500-run'
    if h.sha(dest/'checkpoint.mwckpt')!=proof['sha256'] or h.sha(dest/'checkpoint.mwckpt.zst')!=proof['compressed']:
        raise ValueError('retaining disk: checksum failed')
    ec.get_waiter('volume_available').wait(VolumeIds=[plan['volume']])
    disk=h.data_volume(plan)
    if disk['State']!='available' or disk['Attachments']:raise ValueError('volume still in use')
    ec.delete_volume(VolumeId=plan['volume'])
    plan['released']=time.time();h.save(h.PLAN,plan)
    ec.delete_security_group(GroupId=plan['sg'])
    ec.delete_key_pair(KeyName=plan['name'])
    plan.update(phase='finished',total_upper=h.ceiling(plan))
    h.save(h.PLAN,plan)
    print('FINISHED: verification passed, released guest and disk',flush=True)


def main():
    if not __debug__:raise RuntimeError('do not disable admission checks')
    if h.PLAN.exists():
        plan=h.load(h.PLAN)
        if plan.get('pending') or 'fleet_instance' in plan:raise RuntimeError('unresolved Fleet request')
        if plan.get('attempts') and not plan['attempts'][-1].get('staged'):
            raise RuntimeError('deployment incomplete; inspect before continuing')
    else:
        h.pack()
        plan=h.initialize()
    archive.install()
    if not plan['attempts']:
        archive.publish(dict(phase=1,t=0,state='Spot取得中'),0)
    print('READY budget ceiling',round(h.ceiling(plan),3),flush=True)
    while plan['phase'] in ('ready','running'):
        if plan.get('pending'):raise RuntimeError('unresolved Fleet request; reconcile before retry')
        if not plan['attempts'] or plan['attempts'][-1].get('ended'):
            if time.time()>=plan.get('limit',float('inf'))-3600:
                raise RuntimeError('launch window closed')
            try:
                vm=h.boot(plan)
            except NoCapacity:
                print('NO CAPACITY: retrying both sizes in five minutes',flush=True)
                time.sleep(300)
                continue
        else:vm=plan['attempts'][-1]
        if h.instance(vm)['State']['Name'] in ('shutting-down','terminated'):
            retire(plan,vm,False);continue
        if not vm.get('staged'):h.deploy(plan,vm)
        plan['phase']='running';h.save(h.PLAN,plan)
        verified=monitor(plan,vm)
        if verified:
            h.regional(vm['zone']).terminate_instances(InstanceIds=[vm['id']])
        retire(plan,vm,verified)


if __name__=='__main__':main()
