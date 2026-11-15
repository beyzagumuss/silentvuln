from ticketing.models import TicketStatus


def comment(client, headers, ticket, body="Any update?", **extra):
    return client.post(
        f"/api/v1/tickets/{ticket.id}/comments", headers=headers, json={"body": body, **extra}
    )


def test_staff_reply_moves_ticket_to_pending(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    resp = comment(client, login(desk["agent"]), ticket, "Can you send a screenshot?")

    assert resp.status_code == 201
    assert resp.json()["author_id"] == desk["agent"].id
    status = client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["agent"])).json()[
        "status"
    ]
    assert status == "pending"


def test_customer_reply_reopens_pending_ticket(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"], status=TicketStatus.PENDING)

    comment(client, login(desk["colleague"]), ticket, "Screenshot attached in the email.")

    status = client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["agent"])).json()[
        "status"
    ]
    assert status == "open"


def test_internal_notes_hidden_from_customers(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    agent = login(desk["agent"])
    comment(client, agent, ticket, "Customer is on the legacy plan, escalate.", is_internal=True)
    comment(client, agent, ticket, "Looking into it.")

    staff_view = client.get(f"/api/v1/tickets/{ticket.id}/comments", headers=agent).json()
    customer_view = client.get(
        f"/api/v1/tickets/{ticket.id}/comments", headers=login(desk["customer"])
    ).json()

    assert len(staff_view) == 2
    assert [c["body"] for c in customer_view] == ["Looking into it."]


def test_internal_note_does_not_change_status(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    comment(client, login(desk["agent"]), ticket, "note to self", is_internal=True)

    status = client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["agent"])).json()[
        "status"
    ]
    assert status == "open"


def test_customer_cannot_post_internal_note(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    resp = comment(client, login(desk["customer"]), ticket, "sneaky", is_internal=True)

    assert resp.status_code == 403


def test_outsider_cannot_read_or_comment(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    headers = login(desk["outsider"])

    assert client.get(f"/api/v1/tickets/{ticket.id}/comments", headers=headers).status_code == 404
    assert comment(client, headers, ticket).status_code == 404


def test_closed_ticket_rejects_comments(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"], status=TicketStatus.CLOSED)

    assert comment(client, login(desk["customer"]), ticket).status_code == 409
