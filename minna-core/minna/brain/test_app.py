"""Test-only boundaries; these checks do not certify production clinical safety."""
import json
from fastapi.testclient import TestClient
from minna.brain.app import app, EMERGENCY


def test_internal_auth(monkeypatch):
    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN','test-token')
    assert TestClient(app).post('/v1/chat/completions',json={}).status_code==401


def test_invalid_messages(monkeypatch):
    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN','test-token')
    client=TestClient(app)
    for body in ([],{'messages':[None]},{'messages':'invalid'}):
        assert client.post('/v1/chat/completions',headers={'Authorization':'Bearer test-token'},json=body).status_code==400


def test_emergency_without_vendor(monkeypatch):
    monkeypatch.setenv('BRAIN_INTERNAL_TOKEN','test-token')
    monkeypatch.delenv('DASHSCOPE_API_KEY',raising=False)
    response=TestClient(app).post('/v1/chat/completions',headers={'Authorization':'Bearer test-token'},json={'messages':[{'role':'user','content':'虚构测试：想死'}]})
    assert response.status_code==200
    chunks=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: {')]
    assert ''.join(c['choices'][0]['delta'].get('content','') for c in chunks)==EMERGENCY
    assert response.text.endswith('data: [DONE]\n\n')
