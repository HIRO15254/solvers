"""Fixed-support feasibility for the original two-seat sequence-form game."""
from time import perf_counter
from warnings import catch_warnings, filterwarnings

THRESHOLDS = (0., 1e-6, 1e-4, 1e-3, .005, .01, .02, .05)
FLOW_TOL = 2e-9
PAYOFF_TOL_BB = 2e-8
LP_SECONDS = 10.
MAX_CANDIDATES = 24


def require(condition, message):
    if not condition:
        raise ValueError(message)


def max_abs(np, xs):
    return float(np.abs(xs).max(initial=0.))


def build(original, np, sp, sequence_form):
    # The previous assembler calls its single matrix p0_raw_chips. Give it
    # each actual seat's chips in turn without transposing the OOP/IP axes.
    geometries = [sequence_form({**original.game, 'nodes': [
        n if i not in original.raw else {'p0_raw_chips': original.raw[i][seat].ravel()}
        for i, n in enumerate(original.nodes)
    ]}, np, sp) for seat in (0, 1)]
    a, b = geometries
    require(a.nseq == b.nseq and all((x != y).nnz == 0 for x, y in zip(a.flow, b.flow, strict=True))
            and all(np.array_equal(x, y) for x, y in zip(a.rhs, b.rhs, strict=True)),
            'original matrix coordinate systems differ')
    return a, (a.a, b.a)


def mask_for(seq, columns, threshold):
    np = seq.np
    masks = []
    for n, groups in zip(seq.nseq, seq.groups, strict=True):
        mask = np.zeros(n, dtype=bool)
        mask[0] = True
        for node, pred, ids in groups:
            local = columns[node]
            keep = (local > threshold) & mask[pred]
            empty = mask[pred] & ~keep.any(axis=0)
            idx = np.flatnonzero(empty)
            keep[local[:, idx].argmax(axis=0), idx] = True
            mask[ids] = keep
            require(np.array_equal(keep.any(axis=0), mask[pred]), 'support not predecessor closed')
        masks.append(mask)
    return tuple(masks)


def solve_side(pay, own_flow, dual_flow, rhs, own_mask, dual_mask, numeric):
    """Variables [opponent realization, responding seat's free dual values]."""
    np, _, sp, linprog, warning = numeric
    started = perf_counter()
    n, m = own_flow.shape[1], dual_flow.shape[0]
    require(pay.shape == (dual_flow.shape[1], n) and len(own_mask) == n
            and len(dual_mask) == pay.shape[0], 'invalid support or matrix dimensions')
    # HiGHS accepts <= rows. Keep EVERY row, including those imposed as
    # equalities below and those whose own responder sequence is forbidden.
    upper = sp.hstack((pay, -dual_flow.T), format='csr')
    flow = sp.hstack((own_flow, sp.csr_matrix((own_flow.shape[0], m))), format='csr')
    equality = sp.vstack((flow, upper[dual_mask]), format='csr')
    bounds = [(0., None if allowed else 0.) for allowed in own_mask] + [(None, None)] * m
    require(upper.shape[0] == len(dual_mask), 'lost original dual rows')
    built = perf_counter()
    with catch_warnings():
        filterwarnings('ignore', message=r'Unrecognized options detected: .*threads.*', category=warning)
        result = linprog(np.zeros(n + m), A_ub=upper, b_ub=np.zeros(upper.shape[0]),
                         A_eq=equality, b_eq=np.r_[rhs, np.zeros(dual_mask.sum())], bounds=bounds,
                         method='highs-ds', options={'threads': 1, 'time_limit': LP_SECONDS,
                         'primal_feasibility_tolerance': 1e-10, 'dual_feasibility_tolerance': 1e-10})
    ended = perf_counter()
    status = int(result.status)
    evidence = {'status': status, 'message': result.message, 'simplex_iterations': int(result.nit),
                'variables': n + m, 'all_dual_rows': upper.shape[0], 'tight_support_rows': int(dual_mask.sum()),
                'flow_rows': own_flow.shape[0], 'fixed_zero_variables': int((~own_mask).sum()),
                'assembly_seconds': built - started, 'highs_seconds': ended - built, 'wall_seconds': ended - started}
    if status != 0:
        return evidence, None
    require(result.success and result.x.shape == (n + m,) and np.all(np.isfinite(result.x)), 'invalid HiGHS witness')
    return evidence, (result.x[:n], result.x[n:])


def solve_support(flow, rhs, payoffs, masks, numeric):
    e, f = flow
    er, fr = rhs
    a, b = payoffs
    s, t = masks
    lp0, yu = solve_side(a, f, e, fr, t, s, numeric)
    lp1, xv = solve_side(b.T, e, f, er, s, t, numeric)
    statuses = [lp0['status'], lp1['status']]
    if statuses == [0, 0]:
        y, u = yu
        x, v = xv
        return 'feasible', [lp0, lp1], ((x, y), (u, v))
    if all(status in (0, 2) for status in statuses):
        return 'infeasible', [lp0, lp1], None
    return 'indeterminate', [lp0, lp1], None


def residuals(np, flow, rhs, payoffs, masks, plans, duals):
    a, b = payoffs
    x, y = plans
    values = a @ y, b.T @ x
    rows = []
    for g, c, r, d, mask, utility in zip(flow, rhs, plans, duals, masks, values, strict=True):
        slack = g.T @ d - utility
        row = {'flow_linf': max_abs(np, g @ r - c), 'negative_realization_linf': float((-r).max(initial=0.)),
               'off_support_linf': max_abs(np, r[~mask]), 'dual_violation_linf_bb': float((-slack).max(initial=0.)),
               'support_equalities_linf_bb': max_abs(np, slack[mask]),
               'complementary_product_linf_bb': max_abs(np, r * slack),
               'complementary_sum_abs_bb': abs(float(r @ slack)), 'objective_gap_abs_bb': abs(float(c @ d - r @ utility))}
        require(all(np.isfinite(v) for v in row.values()), 'nonfinite Nash residual')
        require(max(row[k] for k in ('flow_linf', 'negative_realization_linf', 'off_support_linf')) <= FLOW_TOL,
                f'original realization infeasible: {row}')
        require(max(v for k, v in row.items() if k.endswith('_bb')) <= PAYOFF_TOL_BB,
                f'original dual/complementarity infeasible: {row}')
        rows.append(row)
    return rows


def original_witness(seq, payoffs, masks, witness, original):
    np = seq.np
    plans, duals = witness
    raw = residuals(np, seq.flow, seq.rhs, payoffs, masks, plans, duals)
    policy, zero = seq.decode(plans)
    decoded, col_drift, mixed = seq.realize(policy)
    decoded_checks = residuals(np, seq.flow, seq.rhs, payoffs, masks, decoded, duals)
    drift = [max_abs(np, p - d) for p, d in zip(plans, decoded, strict=True)]
    require(max(drift) <= FLOW_TOL, f'decoded realization changed: {drift}')
    a, b = payoffs
    x, y = decoded
    utilities = a @ y, b.T @ x
    matrix_ev = [float(r @ utility) + off for r, utility, off in zip(decoded, utilities, original.offset, strict=True)]
    matrix_br = [seq.br(seat, utility) + original.offset[seat] for seat, utility in enumerate(utilities)]
    dual_br = [float(c @ d) + off for c, d, off in zip(seq.rhs, duals, original.offset, strict=True)]
    traversal = original.score(policy)
    disagreements = {'matrix_ev': max_abs(np, np.asarray(matrix_ev) - traversal['ev_bb']),
                     'matrix_br': max_abs(np, np.asarray(matrix_br) - traversal['br_bb']),
                     'dual_br': max_abs(np, np.asarray(dual_br) - traversal['br_bb'])}
    require(max(disagreements.values()) <= PAYOFF_TOL_BB, f'matrix and independent original scores differ: {disagreements}')
    require(max(map(abs, traversal['gain_bb'])) <= PAYOFF_TOL_BB, f"positive original-game gain: {traversal['gain_bb']}")
    return policy, traversal, {'raw_witness_residuals': raw, 'decoded_witness_residuals': decoded_checks,
        'decoded_realization_linf': drift, 'zero_own_reach_by_seat': zero, 'mixed_live_columns_by_seat': mixed,
        'max_pre_normalization_column_drift': col_drift, 'matrix_vs_traversal_linf_bb': disagreements,
        'allowed_but_zero_by_seat': [int(np.count_nonzero(mask & (r == 0))) for r, mask in zip(plans, masks, strict=True)]}


def wrong_support_control(numeric):
    np, _, sp, *_ = numeric
    a = np.array([[1., 3.], [-1., 5.]])
    b = np.array([[2., 4.], [-1., -3.]])
    q = (a - b) / 2
    flow = (sp.csr_matrix([[1., 1.]]),) * 2
    rhs = (np.ones(1),) * 2
    payoffs = sp.csr_matrix(a), sp.csr_matrix(b)
    full = (np.ones(2, dtype=bool),) * 2
    lower_left = (np.array([False, True]), np.array([True, False]))
    full_status, full_lps, witness = solve_support(flow, rhs, payoffs, full, numeric)
    wrong_status, wrong_lps, _ = solve_support(flow, rhs, payoffs, lower_left, numeric)
    require(full_status == 'feasible' and wrong_status == 'infeasible' and [x['status'] for x in wrong_lps] == [2, 0],
            'wrong-support control did not distinguish original OOP and IP inequalities')
    plans, duals = witness
    x, y = (x.astype(float) for x in lower_left)
    actual_gains = [float((a @ y).max() - x @ a @ y), float((b.T @ x).max() - x @ b @ y)]
    proxy_gains = [float((q @ y).max() - x @ q @ y), float((-q.T @ x).max() + x @ q @ y)]
    require(all(max_abs(np, p - .5) <= FLOW_TOL for p in plans) and actual_gains == [2., 0.]
            and proxy_gains == [0., 0.], 'wrong-support control utilities differ')
    return {'A': a.tolist(), 'B': b.tolist(), 'proxy': q.tolist(), 'full_support_lps': full_lps,
            'full_support_solution': [p.tolist() for p in plans], 'full_support_residuals': residuals(
                np, flow, rhs, payoffs, full, plans, duals), 'lower_left_lps': wrong_lps,
            'lower_left_original_gains': actual_gains, 'lower_left_proxy_gains': proxy_gains}
