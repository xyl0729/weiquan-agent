"""Fast navigation must remain correct against the real offset/limit API."""
import pytest

from tests.test_case_management import case


@pytest.mark.parametrize('limit', [10, 20, 50])
def test_supported_page_sizes_return_consistent_windows(case, limit):
    client, *_ = case
    response = client.get('/api/tools/laws', params={'limit': limit})
    assert response.status_code == 200, response.text
    first = response.json()
    assert first['offset'] == 0 and first['limit'] == limit
    assert len(first['items']) == min(limit, first['total'])
    last_offset = ((first['total'] - 1) // limit) * limit
    last = client.get('/api/tools/laws', params={'offset': last_offset, 'limit': limit}).json()
    assert last['total'] == first['total']
    assert len(last['items']) == first['total'] - last_offset
    if last_offset:
        assert {row['ref'] for row in first['items']}.isdisjoint(row['ref'] for row in last['items'])


@pytest.mark.parametrize('limit', [-1, 0, 51, 10**9, '10.5', 'nan'])
def test_invalid_page_sizes_are_rejected(case, limit):
    client, *_ = case
    assert client.get('/api/tools/laws', params={'limit': limit}).status_code == 422


def test_filter_then_last_page_keeps_the_same_filtered_total(case):
    client, *_ = case
    first = client.get('/api/tools/laws', params={'q': '合同', 'limit': 50})
    assert first.status_code == 200
    data = first.json()
    offset = max(0, ((data['total'] - 1) // 50) * 50)
    last = client.get('/api/tools/laws', params={'q': '合同', 'limit': 50, 'offset': offset}).json()
    assert last['total'] == data['total']
    assert last['query'] == '合同'
    assert all('合同' in row['law_name'] + row['article_no'] + row['content']
               for row in last['items'])
