import sqlite3
from contextlib import contextmanager
from unittest.mock import Mock

import pytest

import subscription_api as api
from database.db_admin_roles import role_allows


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(api.app.config, "TESTING", True)
    monkeypatch.setitem(api.app.config, "PROPAGATE_EXCEPTIONS", False)
    return api.app.test_client()


@pytest.fixture
def support_db(monkeypatch):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            telegram_id INTEGER NOT NULL,
            username TEXT,
            first_name TEXT
        );
        CREATE TABLE support_threads (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE support_messages (
            id INTEGER PRIMARY KEY,
            thread_id INTEGER NOT NULL,
            sender TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            read_at TEXT,
            sender_telegram_id INTEGER
        );
        INSERT INTO users VALUES (1, 700001, 'alice', 'Alice');
        INSERT INTO users VALUES (2, 700002, 'bob', 'Bob');
        INSERT INTO support_threads VALUES (10, 1, 'open', '2026-08-24 10:00:00');
        INSERT INTO support_threads VALUES (20, 2, 'closed', '2026-08-24 11:00:00');
        INSERT INTO support_messages (id,thread_id,sender,body,created_at,read_at) VALUES
            (101, 10, 'user', 'Need help', '2026-08-24 09:58:00', NULL),
            (102, 10, 'admin', 'Looking into it', '2026-08-24 09:59:00', NULL),
            (103, 10, 'user', 'Any update?', '2026-08-24 10:00:00', NULL),
            (201, 20, 'user', 'Resolved', '2026-08-24 11:00:00', '2026-08-24 11:01:00');
        """
    )

    from database.migrations import migration_77
    migration_77(connection)
    connection.execute("ALTER TABLE support_threads ADD COLUMN created_at TEXT")

    @contextmanager
    def fake_get_db():
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    monkeypatch.setattr(api, "get_db", fake_get_db)
    monkeypatch.setattr(api.support_ai.db_support, "get_db", fake_get_db)
    yield connection
    connection.close()


def authorize(monkeypatch, role):
    monkeypatch.setattr(
        api,
        "_admin_access_context",
        lambda: {"actor_id": "test-admin", "role": role},
    )
    monkeypatch.setattr(api, "append_admin_audit", Mock())


def test_thread_list_returns_open_first_with_unread_count(client, support_db, monkeypatch):
    authorize(monkeypatch, "support")

    response = client.get("/api/admin/support/threads")

    assert response.status_code == 200
    assert "no-store" in response.headers["Cache-Control"]
    threads = response.get_json()["threads"]
    assert [thread["id"] for thread in threads] == [10, 20]
    assert threads[0]["last_message"] == "Any update?"
    assert threads[0]["unread"] == 2


def test_thread_detail_returns_messages_and_marks_user_messages_read(
    client, support_db, monkeypatch
):
    authorize(monkeypatch, "viewer")
    monkeypatch.setattr(
        api,
        "get_support_thread",
        lambda thread_id: {
            "id": thread_id,
            "status": "open",
            "telegram_id": 700001,
            "username": "alice",
            "first_name": "Alice",
        },
    )

    response = client.get("/api/admin/support/threads/10")

    assert response.status_code == 200
    assert [message["id"] for message in response.get_json()["messages"]] == [101, 102, 103]
    unread = support_db.execute(
        "SELECT COUNT(*) FROM support_messages "
        "WHERE thread_id=10 AND sender='user' AND read_at IS NULL"
    ).fetchone()[0]
    assert unread == 0


@pytest.mark.parametrize("method", ["get", "post"])
def test_missing_thread_returns_404(client, monkeypatch, method):
    authorize(monkeypatch, "support")
    monkeypatch.setattr(api, "get_support_thread", lambda _thread_id: None)

    response = getattr(client, method)(
        "/api/admin/support/threads/999",
        json={"body": "hello"} if method == "post" else None,
    )

    assert response.status_code == 404
    assert response.get_json()["error"] == "thread_not_found"


@pytest.mark.parametrize("body", ["", "   ", "x" * 4001])
def test_reply_rejects_empty_or_oversized_body(client, monkeypatch, body):
    authorize(monkeypatch, "support")
    monkeypatch.setattr(api, "get_support_thread", lambda _thread_id: {"id": 10})
    add_message = Mock()
    monkeypatch.setattr(api, "add_admin_support_message", add_message)

    response = client.post("/api/admin/support/threads/10", json={"body": body})

    assert response.status_code == 400
    assert response.get_json()["error"] == "invalid_message"
    add_message.assert_not_called()


@pytest.mark.parametrize(
    ("role", "can_read", "can_reply"),
    [
        ("owner", True, True),
        ("operator", True, True),
        ("support", True, True),
        ("viewer", True, False),
        ("finance", False, False),
    ],
)
def test_support_permissions_match_admin_roles(role, can_read, can_reply):
    assert role_allows(role, "support.read") is can_read
    assert role_allows(role, "support.reply") is can_reply


@pytest.mark.parametrize(
    ("role", "method", "expected_status"),
    [
        ("viewer", "get", 404),
        ("viewer", "post", 403),
        ("finance", "get", 403),
        ("support", "post", 404),
    ],
)
def test_endpoint_enforces_read_and_reply_permissions(
    client, monkeypatch, role, method, expected_status
):
    authorize(monkeypatch, role)
    monkeypatch.setattr(api, "get_support_thread", lambda _thread_id: None)

    response = getattr(client, method)(
        "/api/admin/support/threads/999",
        json={"body": "hello"} if method == "post" else None,
    )

    assert response.status_code == expected_status


def test_reply_survives_telegram_delivery_failure(client, monkeypatch):
    authorize(monkeypatch, "support")
    thread = {"id": 10, "telegram_id": 700001}
    saved = {"id": 104, "sender": "admin", "body": "We can help"}
    monkeypatch.setattr(api, "get_support_thread", lambda _thread_id: thread)
    add_message = Mock(return_value=saved)
    monkeypatch.setattr(api, "add_admin_support_message", add_message)
    monkeypatch.setattr(api.config, "BOT_TOKEN", "test-token", raising=False)
    telegram = Mock(side_effect=OSError("telegram unavailable"))
    monkeypatch.setattr(api.urllib.request, "urlopen", telegram)

    response = client.post(
        "/api/admin/support/threads/10", json={"body": "  We can help  "}
    )

    assert response.status_code == 200
    assert response.get_json()["message"] == saved
    assert response.get_json()["telegram_notified"] is False
    add_message.assert_called_once_with(10, -1, "We can help")
    telegram.assert_called_once()


def test_stale_reply_does_not_send_or_overwrite_a_newer_turn(client, support_db, monkeypatch):
    authorize(monkeypatch, "support")
    notify = Mock()
    monkeypatch.setattr(api.config, "BOT_TOKEN", "test-token", raising=False)
    monkeypatch.setattr(api.urllib.request, "urlopen", notify)
    url = "/api/admin/support/threads/10"
    revision = client.get(url).get_json()["revision"]
    assert revision == 103
    support_db.execute(
        "INSERT INTO support_messages(thread_id, sender, body, created_at) VALUES (10,'user','New issue',CURRENT_TIMESTAMP)"
    )
    support_db.commit()
    response = client.post(url, json={"body": "Late reply", "revision": revision})
    assert response.status_code == 409
    assert response.get_json()["error"] == "support_reply_changed"
    notify.assert_not_called()
    assert support_db.execute("SELECT COUNT(*) FROM support_messages WHERE body='Late reply'").fetchone()[0] == 0


def test_reply_revision_checked_inside_write_transaction(client, support_db, monkeypatch):
    authorize(monkeypatch, "support")
    monkeypatch.setattr(api.config, "BOT_TOKEN", "", raising=False)
    url = "/api/admin/support/threads/10"
    payload = {"body": "Answer", "revision": client.get(url).get_json()["revision"]}
    assert client.post(url, json=payload).status_code == 200
    assert client.post(url, json=payload).status_code == 409
    assert support_db.execute("SELECT COUNT(*) FROM support_messages WHERE body='Answer'").fetchone()[0] == 1
    assert client.post(url, json={"body": "Answer", "revision": None}).status_code == 400
    assert client.post("/api/admin/support/threads/20", json={"body": "Closed"}).status_code == 409


def test_reply_survives_audit_failure_after_message_is_persisted(client, monkeypatch):
    authorize(monkeypatch, "support")
    monkeypatch.setattr(api, "get_support_thread", lambda _thread_id: {"id": 10})
    add_message = Mock(return_value={"id": 104, "sender": "admin", "body": "Saved"})
    monkeypatch.setattr(api, "add_admin_support_message", add_message)
    monkeypatch.setattr(api, "append_admin_audit", Mock(side_effect=OSError("audit unavailable")))

    response = client.post("/api/admin/support/threads/10", json={"body": "Saved"})

    assert response.status_code == 200
    add_message.assert_called_once()


@pytest.fixture
def queue_db(support_db):
    support_db.executescript("""
      INSERT INTO users VALUES(3,700003,'carol','Carol'),(4,700004,'dave','Dave'),(5,700005,'eve','Eve');
      INSERT INTO support_threads(id,user_id,status,created_at,updated_at,ai_handoff_reason) VALUES
        (30,3,'open','2026-08-01','2026-08-24 08:00:00',NULL),
        (40,4,'open','2026-08-23','2026-08-24 12:00:00',NULL),
        (50,5,'open','2026-08-22','2026-08-24 13:00:00','manager');
      INSERT INTO support_messages(id,thread_id,sender,body,created_at,read_at,sender_telegram_id) VALUES
        (301,30,'user','Older waiting, already read','2026-08-24 08:00:00','2026-08-24 08:01:00',700003),
        (401,40,'user','AI question','2026-08-24 07:00:00',NULL,700004),
        (402,40,'admin','AI answer','2026-08-24 12:00:00',NULL,0),
        (501,50,'admin','Previous human answer','2026-08-23 18:00:00',NULL,-1),
        (502,50,'user','Need manager','2026-08-24 09:00:00',NULL,700005),
        (503,50,'user','Still waiting','2026-08-24 09:30:00',NULL,700005),
        (504,50,'admin','AI handoff notice','2026-08-24 13:00:00',NULL,0);
    """)
    return support_db


def test_waiting_queue_keeps_read_requests_and_ignores_ai_handoff_notice(client, queue_db, monkeypatch):
    authorize(monkeypatch, 'support')
    result = client.get('/api/admin/support/threads?status=waiting&order=waiting').get_json()
    rows = result['threads']
    assert [row['id'] for row in rows] == [30,50,10]
    assert rows[0]['unread'] == 0
    assert rows[0]['waiting_since'] == '2026-08-24 08:00:00'
    assert rows[1]['waiting_since'] == '2026-08-24 09:00:00'
    assert rows[1]['last_is_ai'] == 1
    assert rows[2]['waiting_since'] == '2026-08-24 10:00:00'
    assert result['total'] == 3


@pytest.mark.parametrize(('order','expected'),[
    ('newest',[50,40,20,10,30]),
    ('unreviewed',[40,50,10,20,30]),
    ('created',[20,10,40,50,30]),
])
def test_queue_order_is_applied_before_pagination(client, queue_db, monkeypatch, order, expected):
    authorize(monkeypatch,'support')
    first = client.get(f'/api/admin/support/threads?order={order}&limit=2').get_json()
    rest = client.get(f'/api/admin/support/threads?order={order}&cursor=2').get_json()
    assert [row['id'] for row in first['threads']+rest['threads']] == expected
    assert first['next_cursor'] == 2
    assert first['total'] == 5


def test_reading_and_human_reply_have_different_effects_on_waiting(client, queue_db, monkeypatch):
    authorize(monkeypatch,'support')
    monkeypatch.setattr(api,'get_support_thread',lambda thread_id:{'id':thread_id,'telegram_id':700005,'status':'open'})
    assert client.get('/api/admin/support/threads/50').status_code == 200
    row = client.get('/api/admin/support/threads?status=waiting&q=eve').get_json()['threads'][0]
    assert row['unreviewed_since'] is None
    assert row['waiting_since'] == '2026-08-24 09:00:00'
    queue_db.execute("UPDATE support_threads SET ai_handoff_reason=NULL WHERE id=50")
    queue_db.execute("INSERT INTO support_messages(id,thread_id,sender,body,created_at,sender_telegram_id) VALUES(505,50,'admin','Human reply','2026-08-24 14:00:00',-1)")
    assert client.get('/api/admin/support/threads?status=waiting&q=eve').get_json()['total'] == 0


def test_closed_and_pending_threads_handle_waiting_without_status_guessing(client, queue_db, monkeypatch):
    authorize(monkeypatch,'support')
    queue_db.execute("UPDATE support_threads SET status='closed' WHERE id=50")
    queue_db.execute("UPDATE support_threads SET status='pending' WHERE id=40")
    rows = client.get('/api/admin/support/threads?status=waiting&order=waiting').get_json()['threads']
    assert [row['id'] for row in rows] == [40,30,10]
    assert rows[0]['waiting_since'] == '2026-08-24 07:00:00'
    assert client.get('/api/admin/support/threads?order=bad').status_code == 400


def test_ai_toggle_permissions_and_no_customer_messages(client,support_db,monkeypatch):
    authorize(monkeypatch,'viewer')
    assert client.patch('/api/admin/support/threads/10/ai',json={'enabled':False}).status_code==403
    authorize(monkeypatch,'support')
    for payload in [{}, {'enabled':'true'}, {'enabled':1}, []]:
        assert client.patch('/api/admin/support/threads/10/ai',json=payload).status_code==400
    before=support_db.execute('SELECT COUNT(*) FROM support_messages').fetchone()[0]
    assert client.patch('/api/admin/support/threads/10/ai',json={'enabled':False}).json['ai']['reason']=='manual'
    assert client.patch('/api/admin/support/threads/10/ai',json={'enabled':True}).json['ai']['reason'] is None
    assert client.patch('/api/admin/support/threads/999/ai',json={'enabled':True}).status_code==404
    assert support_db.execute('SELECT COUNT(*) FROM support_messages').fetchone()[0]==before


def test_closing_case_preserves_manager_ownership(client,support_db,monkeypatch):
    authorize(monkeypatch,'support')
    support_db.execute("UPDATE support_threads SET ai_handoff_reason='human' WHERE id=10")
    assert client.patch('/api/admin/support/threads/10/status',json={'status':'closed'}).status_code==200
    assert client.patch('/api/admin/support/threads/10/status',json={'status':'open'}).status_code==200
    assert support_db.execute('SELECT ai_handoff_reason FROM support_threads WHERE id=10').fetchone()[0]=='human'
