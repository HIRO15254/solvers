"""Separate unrestricted hand responses in a joint McCormick relaxation of nonconstant EV sum."""
from time import perf_counter
from scalar import best_policy, decode, main, previous, replay, require, rows, setup, stop
from private import coefficients, by_hand


def paygrid(m, p, own, opp):
    # One matrix entry per root deal, including both weights and blockers, with no offsets.
    grid=m.np.zeros(m.dims)
    def walk(i,reach):
        if i in m.bb:
            grid[:] += m.bb[i][p]*m.np.outer(*reach)/m.normalizer
            return
        node=m.nodes[i]; actor=node['actor']; pol=(own if p==actor else opp)[i]
        for prob,j in zip(pol,node['children'],strict=True):
            r=reach.copy(); r[actor]=reach[actor]*prob; walk(j,r)
    walk(0,list(m.weights)); return grid if p==0 else grid.T


def run(case,folder):
    m,(early,late),native,cfg,ref,acq=setup(case,folder); np=m.np; start=perf_counter()
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix
    base=m.score(rows(late)); initial=sum(base['gain_bb']); target=initial/2
    orig=[best_policy(m,p,late) for p in (0,1)]
    _,H=coefficients(m,early,late,orig); ids=np.argwhere(H!=0); n0,n1=m.dims; n=n0+n1; z0=n; t0=n+len(ids); dim=t0+n
    baseline=[paygrid(m,p,orig[p],late).sum(axis=1) for p in (0,1)]
    def planes(p,pure):
        l=paygrid(m,p,pure,late); e=paygrid(m,p,pure,early)
        return l.sum(axis=1)-baseline[p], e-l
    c=np.zeros(dim); c[t0:]=1
    for p,s in [(0,slice(0,n0)),(1,slice(n0,n))]:
        c[s]=by_hand(m,p,late,late,None)-by_hand(m,p,early,late,None)
    A=[]; B=[]; groups=[[] for _ in range(n)]; cuts=[]
    def row(terms,b):
        r=np.zeros(dim)
        for i,v in terms: r[i]=v
        A.append(r); B.append(b)
    for k,(i,j) in enumerate(ids):
        z=k+z0; c[z]=H[i,j]; j+=n0
        # z>=0 from bounds; z<=1 redundant. Other three envelope faces:
        row([(z,1),(i,-1)],0); row([(z,1),(j,-1)],0); row([(i,1),(j,1),(z,-1)],1)
    def add(p,ic,sl,indices,pure):
        for h in indices:
            g=h if p==0 else h+n0; r=np.zeros(dim); r[t0+g]=-1
            r[(slice(n0,n) if p==0 else slice(0,n0))]=sl[h]
            groups[g].append(len(A)); A.append(r); B.append(-ic[h])
            actions=[int(pure[i][:,h].argmax()) for i,node in enumerate(m.nodes) if node.get('actor')==p]
            cuts.append((p,int(h),actions))
    for p in (0,1): add(p,*planes(p,orig[p]),range(m.dims[p]),orig[p])
    hist=[]; lower=0.; upper=initial; best=[np.zeros(d) for d in m.dims]; why='iteration_limit'; max_error=0.
    for it in range(128):
        stop(); mat=csr_matrix(np.asarray(A)); rhs=np.array(B)
        lp=linprog(c,A_ub=mat,b_ub=rhs,bounds=[(0,1)]*t0+[(None,None)]*n,method='highs',options={'dual_feasibility_tolerance':1e-10,'primal_feasibility_tolerance':1e-10})
        require(lp.success,lp.message); lam=np.maximum(0.,-lp.ineqlin.marginals)
        for idx in groups:
            s=lam[idx].sum(); require(s>0,'no response weight'); lam[idx]/=s
        # In exact arithmetic epigraph residuals vanish by convex normalization of each group.
        residual=c+mat.T@lam; require(abs(residual[t0:]).max()<1e-12,'epigraph stationarity')
        checked=initial-lam@rhs+np.minimum(0,residual[:t0]).sum()-1e-9; lower=max(lower,float(checked))
        xy=[lp.x[:n0].clip(0,1),lp.x[n0:n].clip(0,1)]; q=decode(m,early,late,xy); actual=m.score(rows(q)); cost=sum(actual['gain_bb'])
        if cost<upper: upper=cost; best=xy
        resp=[]; violations=[]; measured=initial+c[:n]@np.concatenate(xy)+xy[0]@H@xy[1]
        for p in (0,1):
            pure=best_policy(m,p,q); ic,sl=planes(p,pure); realized=ic+sl@xy[1-p]; measured+=realized.sum()
            # Compare the maximum of previously included planes, independent of solver epigraph slack.
            off=0 if p==0 else n0; proposed=np.concatenate([*xy,np.zeros(dim-n)])
            covered=np.array([max(A[k]@proposed-B[k] for k in group) for group in groups[off:off+m.dims[p]]]); v=np.flatnonzero(realized-covered>1e-10)
            resp.append((p,ic,sl,v,pure)); violations.append(len(v))
        err=abs(measured-cost); max_error=max(max_error,float(err)); require(err<1e-10 and lower<=upper,'invalid gain reconstruction/bounds')
        hist.append({'round':it+1,'rows':len(A),'response_rows':len(cuts),'lower_sum_bb':lower,'upper_sum_bb':upper,'lp_primal_sum_bb':float(initial+lp.fun),'proposal_actual_sum_bb':cost,'violated_hands':violations})
        if lower>target: why='excluded'; break
        if upper<=target: why='achieved'; break
        if not any(violations): why='separation_closed_relaxation_unresolved'; break
        for args in resp: add(*args)
    construction=perf_counter()-start; q=decode(m,early,late,best); checked,stock,digest=replay(m,q,folder,native,cfg,ref)
    require(abs(sum(checked['gain_bb'])-upper)<1e-10,'wrong delivered profile')
    if why=='excluded':
        k=3*len(ids)
        previous.emit(folder/'dual.json',{'game':ref['export_sha256'],'best':[v.tolist() for v in best],
            'plans':[[p,h,w,actions] for w,(p,h,actions) in zip(lam[k:],cuts,strict=True) if w>0],
            'facets':[[int(i),int(j),*lam[3*q:3*q+3]] for q,(i,j) in enumerate(ids) if any(lam[3*q:3*q+3])]})
    return {'decision':why,'target_sum_bb':target,'latest_sum_bb':initial,'lower_sum_bb':lower,'upper_sum_bb':upper,'product_cells':len(ids),'hands':m.dims,'rounds':hist,'best_early_fractions':[v.tolist() for v in best],'selected':checked,'max_objective_reconstruction_error_bb':max_error,'construction_s':construction,'acquisition':acq,'stock_replay':stock,'solution_file_sha256':digest,'game':ref['export_sha256'],'peak_python_bytes':native.python_peak()}


if __name__=='__main__': main(run)
