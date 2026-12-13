from app.display import status_line


def test_ok_is_green():
	assert status_line(True, "build") == "\033[32m[OK] build\033[0m"


def test_ko_is_red():
	assert status_line(False, "deploy") == "\033[31m[KO] deploy\033[0m"
