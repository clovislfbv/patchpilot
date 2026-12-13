from app.auth import login, register


def test_register_login():
	register("alice", "s3cret")
	assert login("alice", "s3cret")
	assert not login("alice", "wrong")
	assert not login("bob", "s3cret")
