import json
import secrets
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def call(client, path, status, data=None, method=None):
    body = json.dumps(data).encode() if data is not None else None
    request = Request('http://localhost:8080/auth/' + path, data=body, method=method,
                      headers={'Content-Type': 'application/json'})
    try:
        response = client.open(request, timeout=10)
    except HTTPError as exc:
        response = exc
    with response:
        assert response.status == status, (path, response.status)
        return json.load(response) if status != 204 else None


clients = [build_opener(HTTPCookieProcessor(CookieJar())) for _ in range(2)]
players = []
for client in clients:
    credentials = {'username': 'demo_' + secrets.token_hex(5), 'password': secrets.token_urlsafe(18)}
    account = call(client, 'register', 201, credentials)
    assert call(client, 'me', 200) == account
    players.append((credentials, account))
assert players[0][1]['user_id'] != players[1][1]['user_id']
call(clients[0], 'logout', 204, method='POST')
call(clients[0], 'me', 401)
assert call(clients[1], 'me', 200) == players[1][1]
call(clients[0], 'login', 401, dict(players[0][0], password='incorrect_password'))
assert call(clients[0], 'login', 200, players[0][0]) == players[0][1]
for client in clients:
    call(client, 'logout', 204, method='POST')
print('Два аккаунта, независимые сессии, вход и выход проверены.')
