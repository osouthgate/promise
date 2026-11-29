#!/usr/bin/env python3
"""Find a Rule and watch its tagged Vitest assertion fail in an isolated copy."""

import argparse
from bisect import bisect_right
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from pilot import digest, feature_rules, scenario_hash, unique_pairs

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'skills/promise/templates/starter-map'))
from capability_find import code_files, find, search_page


EVIDENCE = 'trial-evidence.json'
STEPS = ('given', 'when', 'then', 'altitude')
TOKEN = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/|[\w$]+|[^\s]''')
ASSERTION = re.compile(r'^\s*(?:await\s+)?expect\(')
COMPARISONS = {'toBe', 'toEqual', 'toStrictEqual', 'toBeDefined', 'toBeUndefined', 'toBeNull',
               'toBeTruthy', 'toBeFalsy', 'toBeTypeOf', 'toHaveLength', 'toContain', 'toContainEqual', 'toBeGreaterThan',
               'toBeGreaterThanOrEqual', 'toBeLessThan', 'toBeLessThanOrEqual'}


def tokens(text):
    return [token for token in TOKEN.findall(text) if not token.startswith(('//', '/*'))]


def comparison(source):
    if not ASSERTION.match(source):
        return None
    matches = [match for match in TOKEN.finditer(source) if not match[0].startswith(('//', '/*'))]
    awaited = matches[0][0] == 'await'
    if awaited:
        matches.pop(0)
    parts = [match[0] for match in matches]
    expect_end, label = argument_end(parts, 1)
    if expect_end is None:
        return None
    matcher = expect_end + 1
    if parts[matcher:matcher + 2] == ['.', 'not']:
        matcher += 2
    after_expect = parts[matcher:matcher + 3]
    if (len(after_expect) != 3 or after_expect[0] != '.'
            or after_expect[1] not in COMPARISONS or after_expect[2] != '('):
        return None
    matcher_end, _ = argument_end(parts, matcher + 2)
    if matcher_end is None or parts[matcher_end + 1:] not in ([], [';']):
        return None
    expression = parts[:label if label is not None else expect_end] + parts[expect_end:matcher_end + 1]
    return {
        'assertion': digest(json.dumps(expression).encode()),
        'receiver': source[matches[0].start():matches[matcher].start()],
        'matcher': after_expect[1],
        'args': source[matches[matcher + 2].end():matches[matcher_end].start()],
        'awaited': awaited,
    }


def argument_end(parts, opening):
    brackets = {'(': ')', '[': ']', '{': '}'}
    stack, extra = [], None
    for index in range(opening, len(parts)):
        token = parts[index]
        if token in brackets:
            stack.append(brackets[token])
        elif token in brackets.values():
            if not stack or token != stack.pop():
                break
            if not stack:
                return index, extra
        elif len(stack) == 1 and token == ',' and extra is None:
            extra = index
    return None, None


def tag_pattern(key):
    return re.compile(r'''^\s*(?:it|test)\(\s*["'`]\[''' + re.escape(key) + r'\]')


def tagged_body(source, key):
    opening = next((index for index, line in enumerate(source) if tag_pattern(key).match(line)), None)
    if opening is None or tokens(source[opening])[-3:] != ['=', '>', '{']:
        raise ValueError(f'{key}: expected a tagged test with a block-bodied arrow callback')
    body = ''.join(source[opening + 1:])
    depth = 1
    for match in TOKEN.finditer(body):
        token = match[0]
        # A bare slash is ambiguous in a lightweight lexer (division, regex or JSX).
        if token == '/':
            break
        if token == '{':
            depth += 1
        elif token == '}':
            depth -= 1
            if depth == 0:
                return opening, opening + 1 + body.count('\n', 0, match.start())
    raise ValueError(f'{key}: could not locate the tagged test body')


def test_inputs(root, test, key):
    source = within(root, test).read_text(encoding='utf-8').splitlines(keepends=True)
    opening, closing = tagged_body(source, key)
    test_hash = digest(json.dumps(tokens(''.join(source[opening:closing + 1]))).encode())
    matches = {}
    # Ignore lines that look like assertions inside a comment or template literal.
    body = ''.join(source[opening + 1:closing])
    line_starts = [0, *(match.end() for match in re.finditer('\n', body))]
    for token in TOKEN.finditer(body):
        if token[0] not in {'await', 'expect'}:
            continue
        relative = bisect_right(line_starts, token.start()) - 1
        index = opening + relative + 1
        if body[line_starts[relative]:token.start()].strip() or not ASSERTION.match(source[index]):
            continue
        for end in range(index + 1, closing + 1):
            statement = ''.join(source[index:end])
            if match := comparison(statement):
                matches[index + 1] = (end, match)
                break
            if len(tokens(statement)) > 500 or end - index >= 30:
                break
    return source, test_hash, matches


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_pairs)


def within(root, path):
    relative = (root / path).resolve().relative_to(root)
    if Path(path) != relative:
        raise ValueError(f'expected a project-relative regular file path: {path}')
    return root / relative


def files(root, patterns):
    return sorted({path for pattern in patterns for path in root.glob(pattern)
                   if path.is_file() and path.resolve().is_relative_to(root)})


def discover(root, config):
    scenarios, seen_rules = {}, set()
    for path in files(root, config['ruleGlobs']):
        _, rules = feature_rules(path)
        relative = path.relative_to(root)
        for rule_id, rule in rules.items():
            if rule_id in seen_rules:
                raise ValueError(f'duplicate Rule ID {rule_id}')
            seen_rules.add(rule_id)
            for key, scenario in rule['scenarios'].items():
                steps = dict(zip(STEPS, scenario['fields']))
                scenarios[key] = {
                    'id': key, 'ruleId': rule_id, 'title': rule['title'], 'scenario': scenario['title'],
                    'at': f'{relative}:{scenario["line"]}', 'ruleAt': f'{relative}:{rule["line"]}',
                    'subfeature': relative.parent.name + '.' + relative.stem,
                    'status': rule['status'], **steps,
                    'wordsHash': scenario_hash(scenario['fields']),
                    'titleHash': scenario_hash((rule['title'], scenario['title'])),
                }
    return scenarios


def locate_test(root, patterns, key):
    tagged_test = tag_pattern(key)
    hits = [(path.relative_to(root).as_posix(), number)
            for path in files(root, patterns)
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
            if tagged_test.search(line)]
    if len(hits) != 1:
        raise ValueError(f'{key}: expected one tagged test, found {len(hits)}')
    return hits[0]


def invocation(config, test, key, report):
    # Vitest interprets the test-name filter as a regular expression.
    values = {'{test}': test, '{scenario}': re.escape(f'[{key}]'), '{report}': str(report)}
    command = config['command']
    if not all(any(token in arg for arg in command) for token in values):
        raise ValueError('command must use {test}, {scenario} and {report}')
    return [re.sub(r'\{(?:test|scenario|report)\}', lambda match: values[match[0]], arg)
            for arg in command]


def instrument(work, test, key):
    source, _, matches = test_inputs(work, test, key)
    if not matches:
        raise ValueError(f'{key}: no supported standalone expect comparison inside the tagged test body')
    helper = '__promise_trial_' + uuid4().hex
    module = work / (helper + '.mjs')
    shutil.copyfile(Path(__file__).with_name('vitest-comparison.mjs'), module)
    for line, (end, match) in reversed(matches.items()):
        indent = re.match(r'[ \t]*', source[line - 1])[0]
        receiver, matcher, args = (match[field] for field in ('receiver', 'matcher', 'args'))
        prefix = 'await ' if match['awaited'] else ''
        actual, method, expected = (helper + suffix for suffix in ('_a', '_m', '_args'))
        source[line - 1:end] = [
            f'{indent}{{ const {actual} = {receiver}; const {method} = {actual}.{matcher}; '
            f'const {expected} = [{args}]; {prefix}{helper}({line}, {actual}, {method}, {expected}); }}\n'
        ]
    module_import = os.path.relpath(module, (work / test).parent).replace(os.sep, '/')
    if not module_import.startswith('.'):
        module_import = './' + module_import
    source.append(f'\nimport {{ compare as {helper} }} from {json.dumps(module_import)};\n')
    (work / test).write_text(''.join(source), encoding='utf-8')
    return {line: match['assertion'] for line, (_, match) in matches.items()}


def run(root, config, test, key, report, comparisons, *, red=False):
    report.unlink(missing_ok=True)
    trace = report.with_suffix('.jsonl')
    trace.unlink(missing_ok=True)
    summary = report.with_suffix('.summary.json')
    summary.unlink(missing_ok=True)
    token = 'promise-trial-' + uuid4().hex
    command = invocation(config, test, key, report)
    json_reporter = '--reporter=json' in command or any(
        command[index:index + 2] == ['--reporter', 'json'] for index in range(len(command) - 1)
    )
    if not json_reporter:
        raise ValueError(f'{key}: Vitest command must explicitly include --reporter=json')
    command.append(f'--reporter={Path(__file__).with_name("vitest-run-reporter.mjs")}')
    proc = subprocess.run(command, cwd=root,
                          env=dict(os.environ, PROMISE_TRIAL_TRACE=str(trace), PROMISE_TRIAL_RUN=token,
                                   PROMISE_TRIAL_RUN_SUMMARY=str(summary)),
                          capture_output=True, text=True, timeout=120, check=False)
    if not report.exists():
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise ValueError(f'{key}: Vitest produced no JSON report (exit {proc.returncode})'
                         + (f'\n{detail[-1]}' if detail else ''))
    data = read_json(report)
    suites = data['testResults']
    status = 'failed' if red else 'passed'
    if not summary.exists() or read_json(summary) != {
        'moduleCount': 1, 'unhandledCount': 0, 'reason': status,
    }:
        raise ValueError(f'{key}: Vitest did not complete a clean {status} run in {test}')
    if (proc.returncode != int(red) or data['success'] != (not red)
            or data['numPassedTests'] != int(not red) or data['numFailedTests'] != int(red)
            or len(suites) != 1 or Path(suites[0]['name']).resolve() != root / test
            or suites[0]['status'] != status or suites[0].get('message')):
        raise ValueError(f'{key}: expected only the tagged test to be {status} in {test}')
    tests = [case for case in suites[0]['assertionResults'] if case['title'].startswith(f'[{key}]')]
    if len(tests) != 1 or tests[0]['status'] != status:
        raise ValueError(f'{key}: tagged test did not report {status}')
    events = [json.loads(line, object_pairs_hook=unique_pairs)
              for line in trace.read_text(encoding='utf-8').splitlines()] if trace.exists() else []
    if any(item['line'] not in comparisons or item['status'] not in {'passed', 'failed'} for item in events):
        raise ValueError(f'{key}: Vitest returned invalid comparison evidence')
    failures = [item for item in events if item['status'] == 'failed']
    if not red:
        if failures or tests[0]['failureMessages']:
            raise ValueError(f'{key}: a green test suppressed a comparison failure')
        return tests[0]['fullName'], {item['line'] for item in events}

    messages = tests[0]['failureMessages']
    if (len(failures) != 1 or len(messages) != 1
            or messages[0].partition('\n')[0] != f'Error: {token}:{failures[0]["line"]}'):
        raise ValueError(f'{key}: tagged test did not fail a behavioural expect assertion')
    line_number = failures[0]['line']
    return {
        'testName': tests[0]['fullName'], 'assertionAt': f'{test}:{line_number}',
        'assertion': comparisons[line_number],
        'failure': failures[0]['failure'],
    }


def fingerprint(root, *paths):
    return {path: digest(within(root, path).read_bytes()) for path in paths}


def snapshot(root, work):
    links = []

    def ignored(directory, names):
        folder = Path(directory)
        relative = folder.relative_to(root)
        in_dependencies = 'node_modules' in relative.parts
        excluded = {'.git', '.next', '.cache', '.vite', '.npmrc', '.netrc', '.ssh', '.aws'}
        if not in_dependencies:
            excluded.update({'coverage', 'dist'})
        skipped = set()
        for name in names:
            entry = folder / name
            if (name in excluded or name.startswith(('.env', '.promise-trial-'))
                    or entry.suffix in {'.pem', '.key', '.p12'}):
                skipped.add(name)
            elif entry.is_symlink():
                skipped.add(name)
                if in_dependencies:
                    links.append(relative / name)
        return skipped

    shutil.copytree(root, work, symlinks=True, ignore=ignored)
    for relative in links:
        try:
            target = (root / relative).resolve(strict=True).relative_to(root)
        except (FileNotFoundError, RuntimeError, ValueError):
            continue  # Broken or external links cannot be part of the snapshot.
        copied = work / relative
        if (work / target).exists():
            copied.symlink_to(os.path.relpath(work / target, copied.parent),
                              target_is_directory=(work / target).is_dir())


def scenario_changed(scenario, record):
    return any(record.get(field) != scenario[field] for field in ('wordsHash', 'titleHash'))


def watch(root, config, scenario, test, code_path, before_text, after_text):
    key = scenario['id']
    if code_path in files_as_names(root, config['testGlobs'] + config['ruleGlobs']):
        raise ValueError('the mutation must target implementation code, outside the rule and test globs')
    code = within(root, code_path)
    if code.suffix not in {'.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.mts', '.cts'}:
        raise ValueError('the mutation must target a JavaScript or TypeScript source file')
    original = code.read_bytes()
    before, after = before_text.encode(), after_text.encode()
    old_tokens, new_tokens = tokens(before_text), tokens(after_text)
    if not before or original.count(before) != 1 or old_tokens == new_tokens:
        raise ValueError(f'{key}: mutation must replace one matching implementation fragment')
    mutation = digest(json.dumps([old_tokens, new_tokens]).encode())
    paths = (test, code_path)
    artifacts = fingerprint(root, *paths)
    _, test_hash, _ = test_inputs(root, test, key)

    # Use the working files, including uncommitted changes, in a disposable copy.
    with tempfile.TemporaryDirectory(prefix='promise-trial-') as directory:
        temporary = Path(directory)
        work = temporary / 'project'
        report = temporary / 'vitest.json'
        snapshot(root, work)
        if fingerprint(work, *paths) != artifacts:
            raise ValueError(f'{key}: code or test changed while copying the project')
        comparisons = instrument(work, test, key)
        instrumented = fingerprint(work, *paths)
        name, green = run(work, config, test, key, report, comparisons)
        copied_code = work / code_path
        if fingerprint(work, *paths) != instrumented:
            raise ValueError(f'{key}: the green run changed the proof files')
        damaged = original.replace(before, after, 1)
        copied_code.write_bytes(damaged)
        witness = run(work, config, test, key, report, comparisons, red=True)
        if copied_code.read_bytes() != damaged or fingerprint(work, test)[test] != instrumented[test]:
            raise ValueError(f'{key}: the red run changed the proof files')
        copied_code.write_bytes(original)
        restored_name, restored = run(work, config, test, key, report, comparisons)
        if fingerprint(work, *paths) != instrumented:
            raise ValueError(f'{key}: the restored run changed the proof files')
        if name != witness['testName'] or name != restored_name:
            raise ValueError(f'{key}: the green, red and restored runs executed different tests')
        red_line = int(witness['assertionAt'].rsplit(':', 1)[1])
        if red_line not in green & restored:
            raise ValueError(f'{key}: the failing comparison did not pass in both green runs')
    if (artifacts != fingerprint(root, *paths)
            or scenario_changed(discover(root, config)[key], scenario)):
        raise ValueError(f'{key}: proof inputs changed while testing')
    code_line = original.count(b'\n', 0, original.index(before)) + 1
    return {'wordsHash': scenario['wordsHash'], 'titleHash': scenario['titleHash'],
            'test': test, 'testHash': test_hash, 'code': code_path, 'codeAt': f'{code_path}:{code_line}',
            'before': before_text, 'after': after_text,
            'comparisonIndex': list(comparisons).index(red_line),
            'runs': ['green', 'red', 'restored green'],
            'mutation': mutation, 'watchedOn': date.today().isoformat(), **witness}


def files_as_names(root, patterns):
    return {path.relative_to(root).as_posix() for path in files(root, patterns)}


def current_locations(root, scenario, record, test=None):
    if scenario_changed(scenario, record):
        return None
    if test is not None and test != record.get('test'):
        return None
    try:
        _, test_hash, matches = test_inputs(root, record['test'], scenario['id'])
        if not 0 <= record['comparisonIndex'] < len(matches) or test_hash != record['testHash']:
            return None
        line = list(matches)[record['comparisonIndex']]
        comparison = matches[line][1]
        before = record['before'].encode()
        code = within(root, record['code']).read_bytes()
        if comparison['assertion'] != record['assertion'] or not before or code.count(before) != 1:
            return None
        code_line = code.count(b'\n', 0, code.index(before)) + 1
        return {'assertionAt': f'{record["test"]}:{line}', 'codeAt': f'{record["code"]}:{code_line}'}
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return None


def verdict(root, scenario, record):
    if record is None:
        return 'missing'
    return 'recorded' if current_locations(root, scenario, record) else 'stale'


def baseline(root, scenario, ref):
    def git(*args):
        return subprocess.run(['git', *args], cwd=root, capture_output=True, check=False)

    commit = git('rev-parse', '--verify', '--end-of-options', (ref or 'HEAD') + '^{commit}')
    if commit.returncode:
        if ref:
            raise ValueError(f'cannot resolve baseline {ref}')
        return None, None, False
    commit_id = commit.stdout.decode().strip()
    prefix = git('rev-parse', '--show-prefix').stdout.decode().rstrip('\n')
    evidence = git('show', f'{commit_id}:{prefix}{EVIDENCE}')
    key = scenario['id']
    record = (json.loads(evidence.stdout, object_pairs_hook=unique_pairs).get(key)
              if evidence.returncode == 0 else None)
    if record is None and scenario['status'] != 'agreed':
        return None, None, True
    # Find the prior Rule by its stable ID even if its feature file moved.
    rules = git('grep', '--full-name', '-l', '-z', '-E',
                f'^[[:space:]]*@{re.escape(key)}[[:space:]]*$', commit_id, '--', '*.feature')
    if rules.returncode not in (0, 1):
        raise ValueError(f'{key}: could not inspect the reviewed feature baseline')
    with tempfile.TemporaryDirectory(prefix='promise-trial-base-') as directory:
        baseline_path = Path(directory) / 'reviewed.feature'
        for hit in rules.stdout.decode().split('\0'):
            commit_and_prefix = f'{commit_id}:{prefix}'
            if not hit.startswith(commit_and_prefix):
                continue
            blob = git('show', hit)
            if blob.returncode:
                raise ValueError(f'{key}: could not read the reviewed feature')
            baseline_path.write_bytes(blob.stdout)
            _, old_rules = feature_rules(baseline_path)
            old_rule = old_rules.get(scenario['ruleId'], {})
            old = old_rule.get('scenarios', {}).get(key)
            if old:
                return record, {'wordsHash': scenario_hash(old['fields']),
                                'titleHash': scenario_hash((old_rule['title'], old['title']))}, True
    if record is not None:
        raise ValueError(f'{key}: baseline records a proof without the corresponding scenario')
    return None, None, True


def validate_renewal(scenario, candidate, prior, old_words, *fields):
    if prior and scenario_changed(scenario, old_words or prior):
        if any(prior[field] == candidate[field] for field in fields):
            raise ValueError(f'{scenario["id"]}: changed words need a new mutation and assertion')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--base', help='reviewed Git baseline for proof renewal (defaults to HEAD)')
    operations = parser.add_subparsers(dest='operation', required=True)
    operations.add_parser('find').add_argument('query')
    for operation in ('expand', 'check', 'prove'):
        command = operations.add_parser(operation)
        command.add_argument('id')
        if operation == 'prove':
            for option in ('code', 'before', 'after'):
                command.add_argument(f'--{option}', required=True)
    args = parser.parse_args()

    try:
        root = args.config.resolve().parent
        config = read_json(args.config)
        scenarios = discover(root, config)
        evidence = root / EVIDENCE
        original = evidence.read_bytes() if evidence.exists() else b'{}'
        records = json.loads(original, object_pairs_hook=unique_pairs)
        if args.operation == 'find':
            rows = [dict(scenario, aliases=[scenario['ruleId']], scenarios=[scenario])
                    for scenario in scenarios.values()]
            hits = find(rows, args.query)[:5]
            for hit in hits:
                key = hit['id']
                hit['verdict'] = verdict(root, scenarios[key], records.get(key))
            previews = json.loads(search_page(hits))
            for preview in previews:
                preview['status'] = scenarios[preview['id']]['status']
            print('[' + ',\n'.join(json.dumps(preview, separators=(',', ':')) for preview in previews) + ']')
            return 0

        key = args.id
        if key not in scenarios:
            raise ValueError(f'no active scenario {key}')
        scenario = scenarios[key]
        record = records.get(key)
        test, line = locate_test(root, config['testGlobs'], key)
        locations = current_locations(root, scenario, record, test) if record is not None else None
        state = 'missing' if record is None else 'recorded' if locations else 'stale'
        if args.operation == 'expand':
            leads = code_files({'id': key, 'tests': [test]}, str(root))['files']
            print(json.dumps(dict(scenario, test=f'{test}:{line}', verdict=state,
                                  code=([record['code']] if record else leads),
                                  command=shlex.join(invocation(config, test, key, 'trial-report.json')),
                                  currentLocations=locations,
                                  witness=record), indent=2))
        elif args.operation == 'check':
            if state == 'recorded':
                reviewed, words, has_commit = baseline(root, scenario, args.base)
                candidate_agreement = (scenario['status'] == 'agreed' and has_commit
                                       and reviewed is None and words is None)
                if reviewed is None and scenario['status'] == 'agreed' and not candidate_agreement:
                    raise ValueError(f'{key}: agreed proof requires a tracked review baseline')
                validate_renewal(scenario, record, reviewed, words, 'mutation', 'assertion')
                live = watch(root, config, scenario, test, record['code'], record['before'], record['after'])
                if any(live[field] != record[field] for field in
                       ('testName', 'assertion', 'mutation', 'comparisonIndex', 'testHash')):
                    raise ValueError(f'{key}: the replay differs from the recorded proof')
                state = 'current (live green/red/restored green)'
                if candidate_agreement:
                    state += ' / candidate agreement'
                elif reviewed is None:
                    state += ' / unanchored'
            print(f"{key}: {scenario['status']} / {state}")
            return int(not state.startswith('current ('))
        else:
            reviewed, words, _ = baseline(root, scenario, args.base)
            if scenario['status'] == 'agreed' and (reviewed is None or scenario_changed(scenario, words)):
                raise ValueError(f'{key}: prove the rule while it is draft before seeking agreement')
            mutation = digest(json.dumps([tokens(args.before), tokens(args.after)]).encode())
            validate_renewal(scenario, {'mutation': mutation}, reviewed or record, words, 'mutation')
            witness = watch(root, config, scenario, test, args.code, args.before, args.after)
            validate_renewal(scenario, witness, reviewed or record, words, 'assertion')
            records[key] = witness
            with tempfile.TemporaryDirectory(prefix='.promise-trial-', dir=root) as directory:
                staged = Path(directory) / EVIDENCE
                staged.write_text(json.dumps(records, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
                directory_fd = os.open(root, os.O_RDONLY)
                try:
                    fcntl.flock(directory_fd, fcntl.LOCK_EX)
                    if (evidence.read_bytes() if evidence.exists() else b'{}') != original:
                        raise ValueError('evidence changed while testing')
                    staged.replace(evidence)
                finally:
                    os.close(directory_fd)
            print(json.dumps(dict(records[key], scenarioId=key), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(f'trial: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
