"""Use validate only. Compare each optional rule with the approved 8-max input."""
from pathlib import Path
import tomllib
from id_persistence import checksum, load, write
from seat_capacity import STUDY, BASE, RECORDS, GIB, replace_once, validate

ROOM = Path('.cache/room-8max-150bb')
DIRECTORY = STUDY/'study215'
MENU = {
    'sb_over': ('SBのOvercall', 'aggressions == 1 && flats == 1 && position == SB', 'remove call'),
    'bb_over': ('BBのOvercall', 'aggressions == 1 && flats == 1 && position == BB', 'remove call'),
    'bb_double': ('2人Call後のBBスクイーズ', 'aggressions == 1 && flats == 2 && position == BB', 'remove raise'),
    'ip_sq': ('IPのスクイーズ', 'aggressions == 1 && flats == 1 && position in [LJ, HJ, CO, BTN]', 'remove raise'),
    'sq_cold': ('IPスクイーズへのCold 4bet', 'aggressions == 2 && !preflop_participant && last_preflop_aggressor_position in [LJ, HJ, CO, BTN] && pot == 24', 'remove raise'),
    'sb_sq_cold': ('SBスクイーズへのBB Cold 4bet', 'aggressions == 2 && !preflop_participant && position == BB && last_preflop_aggressor_position == SB && pot == 25', 'remove raise'),
    'ip_cold': ('IPのCold 4bet全体', 'aggressions == 2 && !preflop_participant && position in [LJ, HJ, CO, BTN]', 'remove raise'),
    'sb_cold': ('SBのCold 4bet全体', 'aggressions == 2 && !preflop_participant && position == SB', 'remove raise'),
    'bb_cold': ('BBのCold 4bet全体', 'aggressions == 2 && !preflop_participant && position == BB', 'remove raise'),
    'flatter_4': ('3betに先行Callあり、さらに4bet', 'aggressions == 2 && flats >= 1 && preflop_participant', 'remove raise'),
    'over3': ('3betへの2人目のCall', 'aggressions == 2 && flats == 1 && preflop_participant', 'remove call'),
    'over4': ('4betへの2人目のCall', 'aggressions == 3 && flats == 1 && preflop_participant', 'remove call'),
    'five_multi': ('3人以上残るときの非AI 5bet', 'aggressions == 3 && players >= 3 && preflop_participant', 'jam raise >= 1bb'),
    'five': ('非AI 5bet全体', 'aggressions == 3 && preflop_participant', 'jam raise >= 1bb'),
}


def check(binary, path):
    rc, output, err, _ = validate(binary, DIRECTORY, path)
    if rc:
        raise ValueError(f'{path}: {err.read_text(encoding="utf8")}')
    result = load(output)
    assert result['status']=='valid' and result['table']['players']==8
    return result


def main():
    DIRECTORY.mkdir(exist_ok=True)
    history = load(RECORDS/'cold-capacity.json')
    binary = STUDY/'study201/build/release/solvers.exe'
    assert checksum(binary)==history['binary_sha256'] and checksum(STUDY/BASE)==history['source']['sha256']
    base = (STUDY/BASE).read_bytes().decode('utf8')
    original = tomllib.loads(base)['tree']['script']
    text = (ROOM/'room.tree').read_text(encoding='utf8')
    large = tomllib.loads((ROOM/'large.toml').read_text(encoding='utf8'))
    small = tomllib.loads((ROOM/'small.toml').read_text(encoding='utf8'))
    assert large['tree']['params']==dict(tomllib.loads(base)['tree']['params'],ip_flat_limit=1)
    # Stage both actual source files beside the scratch validator's redirected output.
    (DIRECTORY/'room.tree').write_text(text,encoding='utf8')
    room = {}
    for tag, cfg in [('large',large), ('small',small)]:
        path = DIRECTORY/f'{tag}.toml'
        path.write_bytes((ROOM/path.name).read_bytes())
        live = check(binary,path)
        cap = cfg['tree']['params'].get('ip_flat_limit',2)
        assert cap == (1 if tag=='large' else 2)
        assert f'preflop when aggressions == 1 && flats >= {cap} && position in ["LJ", "HJ", "CO", "BTN"] {{ remove call }}' in live['tree']['rules']
        room[tag] = dict(hash=live['configHash'],nodes=live['resources']['nodes'])
        if tag=='small':
            (DIRECTORY/'old.tree').write_text(original,encoding='utf8')
            old = DIRECTORY/'small-before.toml'
            old.write_text(replace_once(path.read_text(encoding='utf8'),'"room.tree"','"old.tree"'),encoding='utf8')
            prior = check(binary,old)
            assert prior['resources']==live['resources']
            assert live['tree']['rules'][:3]+live['tree']['rules'][4:]==prior['tree']['rules']
    # Reuse the historical run's fully specified postflop settings for every estimate.
    approved = replace_once(base,original,text)
    approved = replace_once(approved,'[tree.params]\n','[tree.params]\nip_flat_limit = 1\n')
    anchor = '\n}\n\nflop, turn, river when flop_players == 2'
    record = {}
    for tag, (label, condition, effect) in {'base':('IP Overcall禁止','',''),**MENU}.items():
        rule = f'  when {condition} {{ {effect} }}' if condition else ''
        test = replace_once(approved,anchor,'\n'+rule+anchor) if rule else approved
        estimates = {}
        for threads in ((24,28,32) if tag in ('base','five_multi') else (24,32)):
            target = DIRECTORY/f'{tag}-{threads}.toml'
            target.write_bytes(replace_once(test,'threads = 96',f'threads = {threads}').encode('utf8'))
            report = check(binary,target)
            r = report['resources']
            if tag=='base':
                assert r['nodes']==room['large']['nodes']
                if threads != 28:
                    expected, = [x for x in history['rows'] if x['first']=='any_noIPover' and x['threads']==threads]
                    assert r['nodes']==expected['nodes'] and r['memoryEstimateBytes']==expected['bytes']
                if threads==24:
                    baseline = report['tree']['rules']
            else:
                rules = report['tree']['rules']
                assert len(rules)==len(baseline)+1 and [x for x in rules if x in baseline]==baseline
                assert r['nodes'] < record['base']['nodes']
            estimates[threads] = r['memoryEstimateBytes']/GIB
        record[tag] = dict(label=label, rule=rule, nodes=r['nodes'], gib=estimates)
        print(tag,r['nodes'],*[round(x,3) for x in estimates.values()],flush=True)
    export = RECORDS/'large-approved.toml'
    export.write_bytes((DIRECTORY/'base-24.toml').read_bytes())
    (STUDY/'public/large-approved.toml').write_bytes(export.read_bytes())
    write(RECORDS/'rare-capacity.json',dict(room=room,approved=checksum(export),cases=record))


if __name__=='__main__':
    main()
