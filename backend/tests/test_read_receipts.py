async def test_chat_participants_expose_read_cursor(client, create_user, create_direct_chat):
    user1 = await create_user()
    user2 = await create_user()
    chat_id = await create_direct_chat(user1, user2)

    resp = await client.get("/api/v1/chats", headers=user1["headers"])
    assert resp.status_code == 200
    chat = next(c for c in resp.json() if c["id"] == chat_id)
    assert len(chat["participants"]) == 2
    assert all(
        p["last_read_message_id"] is None and p["last_read_at"] is None
        for p in chat["participants"]
    )


async def test_message_response_has_no_is_read(client, create_user, create_direct_chat):
    user1 = await create_user()
    user2 = await create_user()
    chat_id = await create_direct_chat(user1, user2)

    send = await client.post(
        f"/api/v1/chats/{chat_id}/messages", json={"content": "hi"}, headers=user1["headers"]
    )
    assert send.status_code == 201
    assert "is_read" not in send.json()
