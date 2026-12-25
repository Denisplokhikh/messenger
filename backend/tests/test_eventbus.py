from uuid import uuid4

from app.services.event_bus import encode_event, decode_event

def test_encode_decode_event():
    event = {"event":"new_message","content":"Message"}
    user_ids = [uuid4(),uuid4()]
    encode_result = encode_event(event,user_ids)
    decode_result = decode_event(encode_result)
    assert decode_result == (event,user_ids)