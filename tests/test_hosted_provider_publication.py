import base64
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'starter'))
from adapters import AdapterError
from git_remediation import _digest
from hosted_integrations import GitHub, ArgoCD

BASE = 'a' * 40
HEAD = 'b' * 40
MERGE = 'c' * 40
COMMAND = dict(key='incident-7', path='config/policy.json', base_revision=BASE,
               field='spec.ports[0].limit', expected='100', value='20')
DOCUMENT = dict(spec=dict(ports=[dict(limit=100, name='api')], unrelated=True), kind='Policy')


def pull():
    return dict(number=7, state='open', head=dict(sha=HEAD, repo=dict(full_name='team/mesh')),
                base=dict(ref='main', repo=dict(full_name='team/mesh')),
                user=dict(login='author'), html_url='https://github.com/team/mesh/pull/7')


class Transport:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, path, **kwargs):
        self.calls.append((path, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def github(responses):
    transport = Transport(responses)
    return GitHub('team/mesh', token='test', required_checks=['tests'], transport=transport), transport


def entry(document=DOCUMENT):
    return dict(type='file', encoding='base64', content=base64.b64encode(json.dumps(document).encode()).decode())


def existing(command=COMMAND):
    restored = deepcopy(DOCUMENT)
    restored['spec']['ports'][0]['limit'] = 20
    return [dict(object=dict(sha=HEAD)), dict(message='Restore ' + command['field'] + '\n\nRemediation-Command: ' + _digest(command), tree=dict(sha=HEAD)),
            dict(parents=[dict(sha=BASE)], files=[dict(filename=command['path'], status='modified')]),
            dict(tree=dict(sha=BASE)), entry(), entry(restored), tree(), tree()]


def tree(mode='100644'):
    return dict(truncated=False, tree=[dict(path=COMMAND['path'], mode=mode, type='blob')])


class PublicationContracts(unittest.TestCase):
    def test_publication_restores_only_selected_numeric_field(self):
        client, transport = github([AdapterError('missing', 404), dict(commit=dict(sha=BASE)), entry(),
                                    dict(tree=dict(sha=BASE)), tree('100755'), dict(sha='blob'), dict(sha='tree'),
                                    dict(sha=HEAD), {}, [], pull()])
        result = client.execute(COMMAND)
        blob = next(kwargs['body'] for path, kwargs in transport.calls if path.endswith('/git/blobs'))
        actual = json.loads(base64.b64decode(blob['content']))
        expected = deepcopy(DOCUMENT)
        expected['spec']['ports'][0]['limit'] = 20
        self.assertEqual(actual, expected)
        self.assertEqual(result['revision'], HEAD)
        self.assertEqual(result['pr_number'], 7)
        written_tree = next(kwargs['body'] for path, kwargs in transport.calls if path.endswith('/git/trees') and kwargs.get('body'))
        self.assertEqual(written_tree['tree'][0]['mode'], '100755')

    def test_dry_run_and_stale_preconditions_never_write(self):
        for change in (dict(dry_run=True), dict(base_revision=MERGE), dict(expected='101')):
            client, transport = github([AdapterError('missing', 404), dict(commit=dict(sha=BASE)), entry()])
            if change.get('dry_run'):
                self.assertEqual(client.execute(dict(COMMAND, **change))['status'], 'dry_run')
            else:
                with self.assertRaises(ValueError):
                    client.execute(dict(COMMAND, **change))
            self.assertFalse(any(kwargs.get('body') is not None for _, kwargs in transport.calls))

    def test_retry_reconciles_ref_and_pr_without_writes(self):
        client, transport = github(existing() + [[pull()]])
        self.assertEqual(client.execute(COMMAND)['revision'], HEAD)
        self.assertFalse(any(kwargs.get('body') is not None for _, kwargs in transport.calls))

    def test_recovery_rejects_other_repository_prs(self):
        for side in ('head', 'base'):
            candidate = pull()
            candidate[side]['repo']['full_name'] = 'attacker/mesh'
            client, _ = github(existing() + [[candidate]])
            with self.assertRaises(ValueError):
                client.execute(COMMAND)

    def test_truncated_pr_search_cannot_create_a_duplicate(self):
        client, transport = github(existing() + [[dict(pull(), number=i, head=dict(sha=MERGE)) for i in range(100)], pull()])
        with self.assertRaisesRegex(ValueError, 'pagination'):
            client.execute(COMMAND)
        self.assertFalse(any(kwargs.get('body') is not None for _, kwargs in transport.calls))

    def test_branch_marker_must_be_exact(self):
        responses = existing()
        responses[1]['message'] += '-different-command'
        client, _ = github(responses + [[pull()]])
        with self.assertRaises(ValueError):
            client.execute(COMMAND)

    def test_human_approval_must_not_be_the_pr_author(self):
        review = dict(id=1, state='APPROVED', commit_id=HEAD, user=dict(login='author', type='User'))
        client, _ = github([pull(), [review]])
        with self.assertRaises(ValueError):
            client.approval(7, HEAD)

    def test_ambiguous_ref_write_is_reconciled_on_retry(self):
        client, _ = github([AdapterError('missing', 404), dict(commit=dict(sha=BASE)), entry(),
                            dict(tree=dict(sha=BASE)), tree(), dict(sha='blob'), dict(sha='tree'),
                            dict(sha=HEAD), AdapterError('timeout after remote acceptance')])
        with self.assertRaises(AdapterError):
            client.execute(COMMAND)
        client.transport = Transport(existing() + [[pull()]])
        self.assertEqual(client.execute(COMMAND)['pr_number'], 7)
        self.assertFalse(any(kwargs.get('body') is not None for _, kwargs in client.transport.calls))

    def test_recovery_rejects_mutated_manifest_additional_files_or_mode(self):
        for change in ('manifest', 'scalar-type', 'additional-file', 'parent', 'mode', 'symlink', 'truncated-tree'):
            with self.subTest(change=change):
                responses = existing()
                if change in ('manifest', 'scalar-type'):
                    changed = deepcopy(DOCUMENT)
                    changed['spec']['ports'][0]['limit'] = 20
                    if change == 'manifest':
                        changed['kind'] = 'Unreviewed'
                    else:
                        changed['spec']['unrelated'] = 1
                    responses[5] = entry(changed)
                elif change == 'additional-file':
                    responses[2]['files'].append(dict(filename='other.json', status='modified'))
                elif change == 'parent':
                    responses[2]['parents'][0]['sha'] = MERGE
                elif change == 'mode':
                    responses[7] = tree('100755')
                elif change == 'symlink':
                    responses[6] = tree('120000')
                else:
                    responses[6]['truncated'] = True
                client, transport = github(responses + [[pull()]])
                with self.assertRaises(ValueError):
                    client.execute(COMMAND)
                self.assertFalse(any(kwargs.get('body') is not None for _, kwargs in transport.calls))

    def test_merge_pins_head_and_records_distinct_merge_sha(self):
        review = dict(id=1, state='APPROVED', commit_id=HEAD, user=dict(login='reviewer', type='User'))
        check = dict(id=2, name='tests', head_sha=HEAD, status='completed', conclusion='success', app=dict(slug='github-actions'))
        client, transport = github([pull(), pull(), [review], dict(permission='write'), pull(), dict(total_count=1, check_runs=[check]), dict(merged=True, sha=MERGE)])
        result = client.merge(7, HEAD)
        self.assertEqual(result['revision'], HEAD)
        self.assertEqual(result['deployed_revision'], MERGE)
        self.assertEqual(transport.calls[-1][1]['body']['sha'], HEAD)
        self.assertEqual(transport.calls[-1][1]['method'], 'PUT')


class ArgoResourceContracts(unittest.TestCase):
    resource = dict(namespace='demo', resourceName='policy', version='v1', kind='ConfigMap', group='')
    app = dict(spec=dict(project='demo', source=dict(repoURL='https://github.com/team/mesh', targetRevision='main')))

    def client(self, responses, **kwargs):
        transport = Transport(responses)
        return ArgoCD('https://argocd.example', 'demo-app', 'demo', 'https://github.com/team/mesh',
                      token='test', transport=transport, resource=self.resource, **kwargs), transport

    def test_reads_live_resource_numeric_field_with_explicit_identity(self):
        client, transport = self.client([self.app, dict(manifest=json.dumps(DOCUMENT))])
        self.assertEqual(client.configuration('spec.ports[0].limit'), 100)
        self.assertEqual(transport.calls[-1][0], '/api/v1/applications/demo-app/resource')
        self.assertEqual(transport.calls[-1][1]['params'], dict(project='demo', **self.resource))
        self.assertFalse(any(kwargs.get('body') is not None for _, kwargs in transport.calls))

    def test_missing_or_invalid_live_resource_field_is_held(self):
        for manifest in ('not-json', '{}', 'null'):
            client, _ = self.client([self.app, dict(manifest=manifest)])
            with self.assertRaises(ValueError):
                client.configuration('spec.ports[0].limit')
        client, transport = self.client([self.app])
        client.resource = None
        with self.assertRaises(ValueError):
            client.configuration('data.limit')
        self.assertEqual(len(transport.calls), 1)

    def test_custom_ca_uses_verified_context_and_redirect_protection(self):
        with patch('hosted_integrations.ssl.create_default_context') as context, patch('hosted_integrations.HTTPSHandler') as handler, patch('hosted_integrations.build_opener') as opener:
            client, _ = self.client([], ca_file='cluster-ca.pem')
        context.assert_called_once_with(cafile='cluster-ca.pem')
        handler.assert_called_once_with(context=context.return_value)
        self.assertEqual(type(opener.call_args.args[0]).__name__, 'NoRedirect')
        self.assertIs(client.transport.opener, opener.return_value)


if __name__ == '__main__':
    unittest.main()
