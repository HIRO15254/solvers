"""Deterministic support guesses; only the unrelaxed original LPs can certify."""
from time import perf_counter
from warnings import catch_warnings, filterwarnings

from support import LP_SECONDS, require, residuals, solve_side, wrong_support_control

EDIT_CAP = 32
VIOLATION_TOL = 1e-9
SEED_THRESHOLD = 0.005


class SupportSpace:
    def __init__(self, np, sizes, groups, seed):
        self.np = np
        self.groups = groups
        self.seed = seed
        self.parent = [np.zeros(n, dtype=np.int32) for n in sizes]
        self.where = [[None] * n for n in sizes]
        for seat, seat_groups in enumerate(groups):
            for node, pred, ids in seat_groups:
                self.parent[seat][ids] = pred
                for hand, siblings in enumerate(ids.T):
                    for i in siblings:
                        self.where[seat][i] = node, siblings, hand
            require(all(w is not None for w in self.where[seat][1:]), 'missing sequence group')

    def check(self, masks):
        np = self.np
        for seat, groups in enumerate(self.groups):
            mask = masks[seat]
            require(mask[0], 'empty sequence is not allowed')
            for _, pred, ids in groups:
                require(np.array_equal(mask[ids].any(axis=0), mask[pred]), 'support violates parent/child closure')

    def candidates(self, seat, mask, slack):
        for i, g in enumerate(slack):
            drop = bool(mask[i])
            violation = float(g if drop else -g)
            if violation <= VIOLATION_TOL or i == 0:
                continue
            _, siblings, _ = self.where[seat][i]
            if drop and len(siblings) == 1:
                continue
            yield {'seat': seat, 'sequence': i, 'kind': 'drop' if drop else 'add',
                   'signed_slack_bb': float(g), 'violation_bb': violation}

    def edit(self, masks, choice):
        np = self.np
        seat, i = choice['seat'], choice['sequence']
        old = masks[seat]
        mask = old.copy()
        replacement = None
        if choice['kind'] == 'add':
            while not mask[i]:
                mask[i] = True
                i = int(self.parent[seat][i])
        else:
            node, siblings, hand = self.where[seat][i]
            mask[i] = False
            if not mask[siblings].any():
                alternatives = siblings != i
                replacement = int(siblings[alternatives][self.seed[node][alternatives, hand].argmax()])
                mask[replacement] = True
        for node, pred, ids in self.groups[seat]:
            keep = mask[ids] & mask[pred]
            empty = np.flatnonzero(mask[pred] & ~keep.any(axis=0))
            keep[self.seed[node][:, empty].argmax(axis=0), empty] = True
            mask[ids] = keep
        edited = (mask, masks[1]) if seat == 0 else (masks[0], mask)
        self.check(edited)
        return edited, {**choice, 'sole_sibling_replacement': replacement,
                        'all_added': np.flatnonzero(mask & ~old).tolist(),
                        'all_removed': np.flatnonzero(old & ~mask).tolist()}


def phase_side(pay, opp_flow, response_flow, rhs, opp_mask, response_mask, numeric):
    np, _, sp, linprog, warning = numeric
    start = perf_counter()
    n, m = opp_flow.shape[1], response_flow.shape[0]
    count = response_flow.shape[1]
    base = sp.hstack((pay, -response_flow.T), format='csr')  # -g on [plan, potential]
    elastic = base.multiply(np.where(response_mask, -1., 1.)[:, None])
    ge = sp.hstack((base[response_mask], sp.csr_matrix((int(response_mask.sum()), count))), format='csr')
    relax = sp.hstack((elastic, -sp.eye(count, format='csr')), format='csr')
    upper = sp.vstack((ge, relax), format='csr')
    flow = sp.hstack((opp_flow, sp.csr_matrix((opp_flow.shape[0], m + count))), format='csr')
    bounds = [(0., None if allowed else 0.) for allowed in opp_mask] + [(None, None)] * m + [(0., None)] * count
    built = perf_counter()
    with catch_warnings():
        filterwarnings('ignore', message=r'Unrecognized options detected: .*threads.*', category=warning)
        result = linprog(np.r_[np.zeros(n + m), np.ones(count)], A_ub=upper, b_ub=np.zeros(upper.shape[0]),
                         A_eq=flow, b_eq=rhs, bounds=bounds, method='highs-ds',
                         options={'threads': 1, 'time_limit': LP_SECONDS, 'primal_feasibility_tolerance': 1e-10,
                                  'dual_feasibility_tolerance': 1e-10})
    end = perf_counter()
    report = {'status': int(result.status), 'message': result.message, 'simplex_iterations': int(result.nit),
              'original_rows': count, 'higher_bound_rows': upper.shape[0], 'wall_seconds': end - start,
              'assembly_seconds': built - start, 'highs_seconds': end - built}
    if not result.success:
        return report, None
    require(np.all(np.isfinite(result.x)), 'nonfinite phase-I variables')
    slack = -(base @ result.x[:n + m])
    z = result.x[n + m:]
    violation = np.maximum(np.where(response_mask, slack, -slack), 0.)
    require(float((-slack[response_mask]).max(initial=0.)) <= VIOLATION_TOL
            and float((violation - z).max(initial=0.)) <= VIOLATION_TOL
            and abs(float(violation.sum()) - result.fun) <= VIOLATION_TOL * count,
            'phase-I row arithmetic disagrees with slack optimum')
    report.update(objective_l1_bb=float(result.fun), max_violation_bb=float(violation.max()),
                  violating_rows=[[i, float(slack[i])] for i in np.flatnonzero(violation > VIOLATION_TOL).tolist()])
    return report, slack


def repair(space, flow, rhs, payoffs, masks, numeric, stop, digest, certify):
    np = space.np
    started = perf_counter()
    e, f = flow
    er, fr = rhs
    a, b = payoffs
    attempts = []
    seen = set()
    witness = None
    space.check(masks)

    def run_split(solver, args):
        stop()
        result = solver(*args, numeric)
        stop()
        return result

    for rank in range(EDIT_CAP + 1):
        stop()
        s, t = masks
        ids = [np.flatnonzero(m).tolist() for m in masks]
        seen.add(tuple(m.tobytes() for m in masks))
        sides = [(a, f, e, fr, t, s), (b.T, e, f, er, s, t)]
        exact = [run_split(solve_side, side) for side in sides]
        statuses = [lp['status'] for lp, _ in exact]
        attempt = {'after_applied_edits': rank, 'allowed_sequences_oop_ip': ids, 'support_sha256': digest(ids),
                   'exact_oop_ip': [lp for lp, _ in exact]}
        attempts.append(attempt)
        if statuses == [0, 0]:
            y, u = exact[0][1]
            x, v = exact[1][1]
            try:
                attempt['certificate_checks'], witness = certify(masks, ((x, y), (u, v)))
            except (ValueError, RuntimeError) as ex:
                attempt['postcheck_rejection'] = str(ex)
                reason = 'rejected-postcheck'
            else:
                reason = 'certified'
            break
        if any(status not in (0, 2) for status in statuses):
            reason = 'indeterminate-exact'
            break
        if rank == EDIT_CAP:
            reason = 'edit-cap'
            break
        phases = [run_split(phase_side, side) if status == 2 else (None, None)
                  for side, status in zip(sides, statuses, strict=True)]
        attempt['phase_oop_ip'] = [lp for lp, _ in phases]
        if any(lp is not None and slack is None for lp, slack in phases):
            reason = 'indeterminate-phase'
            break
        options = [item for seat, (_, slack) in enumerate(phases) if slack is not None
                   for item in space.candidates(seat, masks[seat], slack)]
        options.sort(key=lambda item: (-item['violation_bb'], item['seat'], item['sequence']))
        attempt['eligible_options_in_rank_order'] = options
        if not options:
            reason = 'no-eligible-violation'
            break
        edited, attempt['pivot'] = space.edit(masks, options[0])
        key = tuple(m.tobytes() for m in edited)
        attempt['pivot']['next_support_sha256'] = digest([np.flatnonzero(m).tolist() for m in edited])
        attempt['pivot']['applied'] = key not in seen
        if key in seen:
            reason = 'duplicate-support'
            break
        masks = edited
    return {'stop': reason, 'applied_edits': rank, 'attempts': attempts,
            'repair_through_stop_wall_seconds': perf_counter() - started}, witness


def synthetic_controls(numeric, stop, digest):
    np, scipy, sp, linprog, warning = numeric

    def guarded(*args, **kwargs):
        stop()
        result = linprog(*args, **kwargs)
        stop()
        return result

    sensitivity = wrong_support_control((np, scipy, sp, guarded, warning))
    root, kids = np.array([0]), np.array([[1], [2]])
    groups = [[(0, root, kids)], [(1, root, kids)]]
    seed = {i: np.full((2, 1), .5) for i in (0, 1)}
    space = SupportSpace(np, (3, 3), groups, seed)
    flow = (sp.csr_matrix([[1., 0., 0.], [-1., 1., 1.]]),) * 2
    rhs = (np.array([1., 0.]),) * 2
    reports = {}
    for name, mask, games in (
        ('wrong-proxy-start', [[True, False, True], [True, True, False]], ([[1, 3], [-1, 5]], [[2, 4], [-1, -3]])),
        ('dominated-action-drop', [[True] * 3, [True] * 3], ([[2, 2], [0, 0]], [[2, 0], [2, 0]])),
    ):
        payoffs = tuple(sp.csr_matrix(np.pad(pay, ((1, 0), (1, 0)))) for pay in games)

        def certify(masks, witness):
            plans, duals = witness
            checked = residuals(np, flow, rhs, payoffs, masks, plans, duals)
            x, y = plans
            a, b = payoffs
            ay, bx = a @ y, b.T @ x
            gains = [float(ay[1:].max() - x @ ay), float(bx[1:].max() - y @ bx)]
            require(max(map(abs, gains)) <= VIOLATION_TOL, 'synthetic full BR failed')
            return {'full_br_gain': gains, 'residuals': checked, 'realizations': [x.tolist(), y.tolist()]}, witness

        report, _ = repair(space, flow, rhs, payoffs, tuple(map(np.asarray, mask)), numeric, stop, digest, certify)
        require(report['applied_edits'] >= 1 and report['attempts'][0]['phase_oop_ip'] is not None,
                'synthetic repair did not inspect a failed exact support')
        if name == 'dominated-action-drop':
            require(report['stop'] == 'certified' and report['applied_edits'] == 2
                    and all(a['pivot']['kind'] == 'drop' for a in report['attempts'][:-1]),
                    'strict dominance control did not repair by two drops')
        reports[name] = report
    return {'known_wrong_support_sensitivity': sensitivity, 'repair_controls': reports}
