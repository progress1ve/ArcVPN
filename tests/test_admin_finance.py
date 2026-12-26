"""Read-only, in-memory admin reporting regressions."""
from test_admin_user_detail_api import client, detail_db  # noqa: F401


def test_registry_totals_refunds_and_unfulfilled_orders(client, detail_db):
    detail_db.executescript("""
        ALTER TABLE payments ADD COLUMN fulfillment_status TEXT;
        UPDATE payments SET paid_at=datetime('now'), fulfillment_status='applied';
        INSERT INTO payments (id,user_id,order_id,payment_type,operation_type,status,paid_at,amount_cents,amount_stars,fulfillment_status)
        VALUES (11,1,'qa-usd','crypto','new','succeeded',datetime('now'),229,0,'manual_review'),
               (12,1,'qa-stars','stars','new','paid',datetime('now'),0,33,'applied'),
               (13,1,'qa-deposit','cards','topup','paid',datetime('now'),11000,0,'applied'),
               (14,1,'qa-cancel','cards','new','cancelled',datetime('now'),11000,0,NULL),
               (15,2,'qa-refund','cards','new','refunded',datetime('now'),11000,0,NULL),
               (16,2,'qa-partial','cards','new','partially_refunded',datetime('now'),11000,0,NULL),
               (17,2,'qa-free','demo','new','paid',datetime('now'),11000,0,NULL);
    """)
    url = '/api/admin/payments?period=week'
    sales = client.get(url + '&status=successful&sales_only=1&page=900').get_json()
    assert sales['page'] == 1
    assert sales['total'] == sales['weekly'][0]['orders'] == 4
    totals = client.get(url + '&search=qa-').get_json()['totals']
    assert totals == dict(count=7, sales=2, buyers=1, usd=2.29, rub=0, stars=33, refunds=2)
    assert client.get(url + '&status=refunded').get_json()['total'] == 2
    assert client.get(url + '&status=closed').get_json()['total'] == 1
    assert client.get('/api/admin/payments?summary_only=1').get_json()['review_count'] == 1
    assert client.get(url + '&status=review').get_json()['items'][0]['order_id'] == 'qa-usd'
    assert client.get(url + '&search=%2312').get_json()['items'][0]['order_id'] == 'qa-stars'
    assert client.get(url + '&search=%40owner').get_json()['total'] == 5
    assert client.get(url + '&date_from=2025-02-29').status_code == 400
    assert client.get(url + '&date_from=2025-04-02&date_to=2025-04-01').status_code == 400


def test_cohorts_and_first_sales_deduplicate_subscribers(client, detail_db):
    detail_db.executescript("""
        UPDATE payments SET paid_at=datetime('now');
        INSERT INTO payments (id,user_id,order_id,payment_type,operation_type,status,paid_at,amount_cents)
        VALUES (11,1,'qa-second','cards','new','paid',datetime('now'),1000),
               (12,2,'qa-previous','cards','new','paid',datetime('now'),1000),
               (13,3,'qa-lapsed','cards','renew','paid',datetime('now'),1000),
               (14,3,'qa-refund','cards','new','refunded',datetime('now'),1000);
    """)
    report = client.get('/api/admin/acquisition?scope=retention').get_json()
    row, = report['cohorts']
    assert row['buyers'] == 3
    assert (row['active'], row['free'], row['inactive'], row['repeat_buyers']) == (1, 1, 1, 1)
    sales = client.get('/api/admin/sales-stats').get_json()
    assert sales['first_paid_users'] == 3
    assert client.get('/api/admin/sales-stats?start_date=2025-02-30').status_code == 400
    detail_db.execute("UPDATE payments SET paid_at=datetime('now','-7 months') WHERE id=1")
    rows = client.get('/api/admin/acquisition?scope=retention').get_json()['cohorts']
    assert rows[0]['buyers'] == 2
    assert client.get('/api/admin/sales-stats?days=30').get_json()['first_paid_users'] == 2


def test_profit_pagination_never_drops_old_recurring_expenses(client, detail_db):
    detail_db.executescript("""
        ALTER TABLE tariffs ADD COLUMN duration_days INTEGER DEFAULT 30;
        CREATE TABLE service_expenses (
          id INTEGER PRIMARY KEY, title TEXT, category TEXT, amount_cents INTEGER,
          incurred_on TEXT, recurring_monthly INTEGER, note TEXT, created_at TEXT
        );
        INSERT INTO service_expenses VALUES
          (1, 'Recurring', 'hosting', 12345, '2022-05-01', 1, NULL, CURRENT_TIMESTAMP);
    """)
    detail_db.executemany("""INSERT INTO service_expenses (title, amount_cents, incurred_on)
        VALUES (?,100,'2026-03-15')""", [(str(i),) for i in range(510)])
    report = client.get('/api/admin/expenses?month=2026-03').get_json()
    assert len(report['expenses']) == 50
    assert report['total'] == 511
    assert report['summary']['month_expenses_rub'] == 633.45
    last = client.get('/api/admin/expenses?month=2026-03&page=11').get_json()
    assert last['summary'] == report['summary']
    assert len(last['expenses']) == 11
    april = client.get('/api/admin/expenses?month=2026-04&scope=month').get_json()
    assert april['total'] == 1
    assert april['summary']['month_expenses_rub'] == 123.45


def test_expense_invalid_input_is_rejected_before_writing(client, detail_db):
    inputs = [
        {"amount_rub": "0.001"},
        {"amount_rub": 1.323},
        {"amount_rub": "NaN"},
        {"amount_rub": 101000000},
        {"incurred_on": "2026-02-31"},
        {"recurring_monthly": "false"},
    ]
    for override in inputs:
        body = {"title": "QA", "amount_rub": 5, "incurred_on": "2026-01-01", **override}
        assert client.post("/api/admin/expenses", json=body).status_code == 400
