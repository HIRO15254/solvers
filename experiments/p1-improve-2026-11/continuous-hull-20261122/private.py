"""Feasible fixed-response lower bound when both seats mix separately for each hand."""
from time import perf_counter
from scalar import best_policy, decode, main, replay, require, rows, setup, stop
from hand_screen import by_hand


def coefficients(m, early, late, witnesses):
    np=m.np; linear=[]
    for p in (0,1):
        def component(q):
            return by_hand(m,p,q,witnesses[1-p],1-p)-by_hand(m,p,q,late,None)
        linear.append(component(early)-component(late))
    cross=np.zeros(m.dims)
    def walk(i,a,b):
        if i in m.bb:
            cross[:] -= (m.bb[i][0]+m.bb[i][1])*np.outer(a[0]-b[0],a[1]-b[1])/m.normalizer
            return
        n=m.nodes[i]; p=n['actor']
        for k,j in enumerate(n['children']):
            x,y=a.copy(),b.copy(); x[p]=a[p]*early[i][k]; y[p]=b[p]*late[i][k]; walk(j,x,y)
    walk(0,list(m.weights),list(m.weights))
    return linear,cross


def run(case,folder):
    m,(early,late),native,cfg,ref,acq=setup(case,folder); start=perf_counter(); np=m.np
    base=m.score(rows(late)); value=sum(base['gain_bb']); target=value/2
    witnesses=[best_policy(m,p,late) for p in (0,1)]
    (a,b),cross=coefficients(m,early,late,witnesses); error=0.; audited=[]
    def check(x,y):
        nonlocal error
        stop(); q=decode(m,early,late,(x,y)); score=m.score(rows(q)); achieved=[]
        for p in (0,1):
            pair={i:(witnesses[p][i] if m.nodes[i]['actor']==p else pol) for i,pol in q.items()}
            achieved.append(m.score(rows(pair))['ev_bb'][p])
        fixed=sum(achieved)-sum(score['ev_bb']); analytic=value+a@x+b@y+x@cross@y
        err=abs(analytic-fixed); error=max(error,float(err)); require(err<1e-10 and all(h<=br+1e-10 for h,br in zip(achieved,score['br_bb'])), 'fixed-response polynomial failed')
        return score,q
    radii=[]; unresolved=None
    for k in range(16,-1,-1):
        r=2.**-k
        lower=max(0.,float(value+r*(np.minimum(a,0).sum()+np.minimum(b,0).sum())+r*r*np.minimum(cross,0).sum())-1e-9)
        radii.append({'radius':r,'lower_sum_bb':lower,'excluded':lower>target})
        if lower<=target and unresolved is None: unresolved=r
        for tag,x,y in [('interior',r*(np.arange(len(a))+.25)/len(a),r*(np.arange(len(b))[::-1]+.75)/len(b)),('corners',r*(np.arange(len(a))%2),r*(1-np.arange(len(b))%2))]:
            score,_=check(x,y); upper=sum(score['gain_bb']); require(upper>=lower,'invalid lower bound'); audited.append([r,tag,upper])
    radius=unresolved or 0.; x=radius*(a<0); y=radius*(b<0); actual,q=check(x,y); construction=perf_counter()-start
    delivered,stock,digest=replay(m,q,folder,native,cfg,ref); require(abs(sum(actual['gain_bb'])-sum(delivered['gain_bb']))<1e-10,'wrong selected candidate')
    return {'decision':'candidate_meets_half' if sum(actual['gain_bb'])<=target else ('whole_hull_excluded' if unresolved is None else 'larger_boxes_unresolved'), 'lower_sum_bb':radii[-1]['lower_sum_bb'],'upper_sum_bb':min(sum(actual['gain_bb']),value,*[r[2] for r in audited]),'latest':base,'target_sum_bb':target,'radii':radii,'audited':audited,'max_witness_polynomial_error_bb':error,'linear_coefficients':[a.tolist(),b.tolist()],'rake_cross_coefficients':cross.tolist(),'selected_radius':radius,'selected_num_early':[int((x>0).sum()),int((y>0).sum())],'candidate':actual,'construction_including_audits_s':construction,'acquisition':acq,'stock_replay':stock,'solution_file_sha256':digest,'game':ref['export_sha256'],'peak_python_bytes':native.python_peak()}


if __name__=='__main__': main(run)
