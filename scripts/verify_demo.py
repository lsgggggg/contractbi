#!/usr/bin/env python3
"""Check showcase permissions and dashboard persistence over the installed HTTP surface."""
import argparse
from http.cookiejar import CookieJar
import json
from pathlib import Path
import time
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
from uuid import uuid4


class Showcase:
    def __init__(self, url):
        self.url = url.rstrip('/')
        self.client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        self.csrf = None
        self.metadata = self.request('/api/v1/demo/bootstrap')
        assert set(self.metadata) == {'enabled', 'mode', 'workspace_id', 'catalog_release_id',
                                     'default_actor_id', 'personas', 'presets', 'default_board'}
        assert self.metadata['enabled'] and self.metadata['mode'] == 'offline'
        assert self.metadata['workspace_id'] == 'w_showcase'
        self.workspace = '/api/v1/workspaces/' + self.metadata['workspace_id']
        print('GET /api/v1/demo/bootstrap 200 offline')

    def request(self, path, body=None):
        headers = {'Origin': self.url, 'Accept': 'application/json'}
        raw = None
        if body is not None:
            headers.update({'Content-Type': 'application/json', 'Idempotency-Key': uuid4().hex})
            if self.csrf:
                headers['X-CSRF-Token'] = self.csrf
            raw = json.dumps(body).encode()
        with self.client.open(Request(self.url + path, data=raw, headers=headers), timeout=10) as reply:
            if path.startswith('/api/v1/demo/'):
                assert reply.status == 200 and reply.headers['Cache-Control'] == 'no-store'
            return json.load(reply)

    def switch(self, actor):
        session = self.request('/api/v1/demo/session', {'actor_id': actor})
        assert session['actor_id'] == actor and session['workspace_id'] == self.metadata['workspace_id']
        assert session['identity_mode'] == 'synthetic_demo'
        assert 'bootstrap_token' not in session and 'cookie_token' not in session
        self.csrf = session['csrf_token']
        print(f'POST /api/v1/demo/session 200 {actor}')
        return session

    def catalog(self):
        return self.request(self.workspace + '/catalog/releases/' + self.metadata['catalog_release_id'])

    def dashboard(self, identifier):
        return self.request(self.workspace + '/dashboards/' + identifier)

    def query(self, scenario='showcase_total', output='both', *, expected_outcome='answered'):
        job = self.request(self.workspace + '/requests', {
            'schema_version': 'openbi/request_submission/v1',
            'object_id': 'request_' + uuid4().hex,
            'workspace_id': self.metadata['workspace_id'],
            'provenance': {'origin': 'user', 'producer': 'contractbi', 'parents': []},
            'locale': 'en', 'output_mode': output, 'mode': 'offline_scenario',
            'payload': {'scenario_id': scenario},
        })
        path = self.workspace + '/jobs/' + job['object_id']
        deadline = time.monotonic() + 90
        while job['state'] in {'created', 'running'} and time.monotonic() < deadline:
            time.sleep(0.15)
            job = self.request(path)
        assert job['outcome'] == expected_outcome, job
        return job

    def result(self, identifier):
        return self.request(self.workspace + '/results/' + identifier)


def verify(url, previous=None):
    demo = Showcase(url)
    demo.switch('demo_editor')
    assert set(demo.catalog()['allowed_metric_ids']) == {'m_used', 'm_rows', 'm_meter_end'}
    if previous:
        assert demo.metadata['catalog_release_id'] == previous['catalog_release_id']
        restored = demo.dashboard(previous['dashboard_id'])
        assert restored['version']['object_id'] == previous['version_id']
        assert restored['results'][0]['rows'] == [['107707.42']]
        print('Saved editor dashboard and catalog survived replacement')
    full_job = demo.query()
    full = demo.dashboard(full_job['outputs']['document_id'])
    assert full['results'][0]['rows'] == [['107707.42']]
    matrix_job = demo.query('showcase_matrix')
    matrix = demo.result(matrix_job['outputs']['result_ids'][0])
    assert matrix['row_count'] == 180 and ['East-D', '2026-09-15', None] in matrix['rows']
    assert matrix['completeness']['status'] == 'incomplete' and matrix['completeness']['missing_cells'] == 1
    records = demo.query('showcase_records', output='number')
    assert demo.result(records['outputs']['result_ids'][0])['rows'] == [[180]]
    demo.switch('demo_analyst')
    assert demo.catalog()['allowed_metric_ids'] == ['m_used']
    demo.query('showcase_records', expected_outcome='denied')
    restricted = demo.query(output='number')
    assert demo.result(restricted['outputs']['result_ids'][0])['rows'] == [['27588.20']]
    print('Identical query: Full Demo 107707.42 kWh, Restricted Analyst 27588.20 kWh (North-A and North-B)')
    return {'catalog_release_id': demo.metadata['catalog_release_id'],
            'dashboard_id': full['version']['dashboard_id'], 'version_id': full['version']['object_id']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    state = parser.add_mutually_exclusive_group()
    state.add_argument('--write-receipt', type=Path)
    state.add_argument('--verify-receipt', type=Path)
    args = parser.parse_args()
    previous = json.loads(args.verify_receipt.read_text()) if args.verify_receipt else None
    receipt = verify(args.url, previous)
    if args.write_receipt:
        args.write_receipt.write_text(json.dumps(receipt) + '\n')
